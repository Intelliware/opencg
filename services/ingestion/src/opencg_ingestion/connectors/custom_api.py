"""A YAML-configured JSON API on the connector framework (add-custom-api-connector).

One source reads one JSON response from one configured URL with `GET` per run,
through `safe_http` (SSRF guard, pinned connections, size and time caps). A
JSONPath expression selects the records and one expression per field maps each
record to a document with the URI `custom-api://<source name>/<id>`.

Response content is untrusted data: it is parsed with `json.loads`, walked by a
JSONPath library that evaluates no code (with the regex functions removed),
and always sent to the paragraph chunker. Nothing in it is executed or handed
to an external program.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import math
import os
import re
import socket
from typing import Any, ClassVar, Literal
from urllib.parse import quote

import httpcore
import httpx
from jsonpath import JSONPathEnvironment
from jsonpath.exceptions import JSONPathError
from opencg_shared.metrics import record_ingestion_skip
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from opencg_ingestion.connectors.base import (
    ChangeSet,
    ChunkPlan,
    Connector,
    Document,
    DocumentMetadata,
    ItemRef,
    Source,
    stable_entity_id,
)
from opencg_ingestion.connectors.git import MAX_FILE_BYTES
from opencg_ingestion.safe_http import FetchPolicy, Resolver, UnsafeUrlError, check_url, safe_get

log = logging.getLogger(__name__)

NAME = "custom-api"
ACCEPTED_TYPES = ("application/json", "application/+json")
MAX_ID_CHARS = 512
MAX_TITLE_CHARS = 500
MAX_LABEL_CHARS = 200
MAX_BODY_PARTS = 10_000
MAX_METADATA_MATCHES = 100
MAX_METADATA_BYTES = 64 * 1024
MAX_HEADERS = 20
MAX_METADATA_KEYS = 20
MIN_SECRET_CHARS = 4  # as the framework's redaction (sources.MIN_REDACT_LENGTH)

_TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")
_PRINTABLE = re.compile(r"^[\x20-\x7e]*\Z")
_HOSTNAME = re.compile(
    r"^(?=.{1,253}\Z)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\Z"
)
_METADATA_KEY = re.compile(r"^[a-z][a-z0-9_]{0,62}\Z")
RESERVED_METADATA = frozenset({"record_id", "path", "chunk_index", "heading_path", "symbol_id"})
_CREDENTIAL_NAMES = frozenset({"authorization", "proxy-authorization", "cookie"})
_CREDENTIAL_WORDS = ("auth", "token", "key", "secret", "password", "session")
_ROUTING_NAMES = frozenset(
    {
        "host",
        "content-length",
        "transfer-encoding",
        "connection",
        "keep-alive",
        "te",
        "trailer",
        "upgrade",
        "expect",
        "accept-encoding",
    }
)


def jsonpath_env() -> JSONPathEnvironment:
    """RFC 9535 JSONPath without `match` and `search`: no regex runs over untrusted data."""
    env = JSONPathEnvironment()
    for name in ("match", "search"):
        env.function_extensions.pop(name, None)
    return env


_ENV = jsonpath_env()


def _compile(expression: str):
    try:
        return _ENV.compile(expression)
    except JSONPathError as exc:
        first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        raise ValueError(f"not a valid JSONPath expression ({first})") from None


class CustomApiError(RuntimeError):
    """A run of a custom API source failed; the message holds no response text."""


class AuthOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    header: str
    secret: str = Field(min_length=1)
    prefix: str = ""

    @field_validator("header")
    @classmethod
    def _header(cls, value: str) -> str:
        if not _TOKEN.match(value):
            raise ValueError("must be a valid HTTP header name")
        if value.lower() in _ROUTING_NAMES or value.lower().startswith("proxy-"):
            raise ValueError(f"{value!r} changes how the request is routed or framed")
        return value

    @field_validator("prefix")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not _PRINTABLE.match(value):
            raise ValueError("must be printable ASCII")
        return value


class FieldsOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    body: str
    title: str | None = None
    revision: str | None = None
    classification_key: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("id", "body", "title", "revision", "classification_key")
    @classmethod
    def _path(cls, value: str | None) -> str | None:
        if value is not None:
            _compile(value)
        return value

    @field_validator("metadata")
    @classmethod
    def _metadata(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > MAX_METADATA_KEYS:
            raise ValueError(f"at most {MAX_METADATA_KEYS} keys")
        for key, expression in value.items():
            if not _METADATA_KEY.match(key):
                raise ValueError(
                    f"key {key!r} must be lowercase letters, digits and underscores, "
                    "starting with a letter"
                )
            if key in RESERVED_METADATA:
                raise ValueError(f"key {key!r} is written by the pipeline itself")
            try:
                _compile(expression)
            except ValueError as exc:
                raise ValueError(f"{key}: {exc}") from None
        return value


class CustomApiOptions(BaseModel):
    """A custom API source's `options` (design D2). Field order matters: `url` reads the two before it."""

    model_config = ConfigDict(extra="forbid")

    allow_http: bool = False
    allow_private_hosts: list[str] = Field(default_factory=list)
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    auth: AuthOptions | None = None
    records: str = "$[*]"
    fields: FieldsOptions
    body_format: Literal["text", "markdown"] = "text"
    ca_file: str | None = None
    timeout_seconds: float = Field(default=30, ge=1, le=120)
    max_response_bytes: int = Field(default=10_000_000, ge=1024, le=50_000_000)
    max_records: int = Field(default=5000, ge=1, le=50_000)

    @field_validator("allow_private_hosts")
    @classmethod
    def _hosts(cls, value: list[str]) -> list[str]:
        hosts = []
        for host in value:
            lowered = host.strip().lower()
            if not _HOSTNAME.match(lowered):
                raise ValueError(
                    f"{host!r} is not a bare hostname (no scheme, port, path, wildcard or CIDR)"
                )
            hosts.append(lowered)
        return hosts

    @field_validator("url")
    @classmethod
    def _url(cls, value: str, info: ValidationInfo) -> str:
        schemes = {"https", "http"} if info.data.get("allow_http") else {"https"}
        policy = FetchPolicy(
            schemes=frozenset(schemes),
            allow_private_hosts=frozenset(info.data.get("allow_private_hosts") or ()),
        )
        try:
            parsed = check_url(value, policy)
        except UnsafeUrlError as exc:
            hint = " (set allow_http: true for plain http)" if value.startswith("http:") else ""
            raise ValueError(f"{exc}{hint}") from None
        if parsed.fragment:
            raise ValueError("must not have a fragment")
        return value

    @field_validator("headers")
    @classmethod
    def _headers(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > MAX_HEADERS:
            raise ValueError(f"at most {MAX_HEADERS} headers")
        for name, header_value in value.items():
            lowered = name.lower()
            if not _TOKEN.match(name):
                raise ValueError(f"{name!r} is not a valid HTTP header name")
            if lowered in _CREDENTIAL_NAMES or any(w in lowered for w in _CREDENTIAL_WORDS):
                raise ValueError(
                    f"{name!r} looks like a credential; send it with `auth` and a secret reference"
                )
            if lowered in _ROUTING_NAMES or lowered.startswith("proxy-"):
                raise ValueError(f"{name!r} changes how the request is routed or framed")
            if not _PRINTABLE.match(str(header_value)):
                raise ValueError(f"the value of {name!r} has a control character")
        return value

    @field_validator("records")
    @classmethod
    def _records(cls, value: str) -> str:
        _compile(value)
        return value

    @field_validator("ca_file")
    @classmethod
    def _ca_file(cls, value: str | None) -> str | None:
        if value is not None and not os.path.isabs(value):
            raise ValueError("must be an absolute path")
        return value


def _canonical(value: Any) -> str:
    # ensure_ascii escapes lone surrogates, so any parsed JSON value hashes.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _strings(value: Any):
    """Every string in a JSON value, dict keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _storable(text: str) -> bool:
    if "\x00" in text:
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _label(value: Any) -> str | None:
    """A string or finite number as text, for a revision or a classification key."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value
    elif isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)):
        text = str(value)
    else:
        return None
    return text if 0 < len(text) <= MAX_LABEL_CHARS else None


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


class CustomApiConnector(Connector):
    """A JSON API source (design D1 to D9)."""

    name = NAME
    options_model = CustomApiOptions

    # Test seams, read from the class: production uses the network.
    transport: ClassVar[httpx.BaseTransport | None] = None
    resolver: ClassVar[Resolver] = socket.getaddrinfo
    inner_backend: ClassVar[httpcore.NetworkBackend | None] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        opts: CustomApiOptions = self.options
        self._records = _ENV.compile(opts.records)
        fields = opts.fields
        self._id_path = _ENV.compile(fields.id)
        self._body_path = _ENV.compile(fields.body)
        self._title_path = _ENV.compile(fields.title) if fields.title else None
        self._revision_path = _ENV.compile(fields.revision) if fields.revision else None
        self._key_path = (
            _ENV.compile(fields.classification_key) if fields.classification_key else None
        )
        self._metadata_paths = {k: _ENV.compile(v) for k, v in fields.metadata.items()}
        self._listed = False
        self._refs: list[ItemRef] = []
        self._docs: dict[str, Document | None] = {}
        self._keys: dict[str, str | None] = {}
        self._cursor: str | None = None
        self._invalid = 0

    # --- settings ------------------------------------------------------------

    @classmethod
    def uri_prefix_for(cls, source: Source) -> str:
        return f"{NAME}://{source.name}/"

    @classmethod
    def validate_source(cls, source: Source) -> None:
        opts = CustomApiOptions.model_validate(source.options)
        if opts.auth is None:
            return
        if opts.auth.secret not in source.secrets:
            raise ValueError(f"secrets.{opts.auth.secret}: the auth header needs this secret")
        if opts.allow_http:
            raise ValueError("options.auth: a credential needs https; remove allow_http")
        if any(name.lower() == opts.auth.header.lower() for name in opts.headers):
            raise ValueError(f"options.headers: {opts.auth.header!r} is also the auth header")

    @classmethod
    def sensitive_strings(cls, source: Source) -> dict[str, str]:
        strings = super().sensitive_strings(source)
        url = str(source.options.get("url", ""))
        try:
            host = httpx.URL(url).host
        except (httpx.InvalidURL, TypeError, ValueError):
            host = ""
        if len(host) >= 4:
            strings.setdefault(host, "<options.url host>")
        for allowed in source.options.get("allow_private_hosts") or []:
            if isinstance(allowed, str) and len(allowed) >= 4:
                strings.setdefault(allowed, "<allowed host>")
                strings.setdefault(allowed.lower(), "<allowed host>")
        return strings

    # --- the listing -----------------------------------------------------------

    def _request_headers(self) -> tuple[dict[str, str], list[str]]:
        opts: CustomApiOptions = self.options
        headers = dict(opts.headers)
        if not any(name.lower() == "accept" for name in headers):
            headers["Accept"] = "application/json"
        if opts.auth is None:
            return headers, []
        secret = self.secrets.get(opts.auth.secret)
        if secret is None:
            raise CustomApiError(f"secret {opts.auth.secret!r} is not set")
        value = opts.auth.prefix + secret
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise CustomApiError(f"secret {opts.auth.secret!r} contains a control character")
        headers[opts.auth.header] = value
        return headers, [opts.auth.header]

    def _fetch_records(self) -> list[Any]:
        opts: CustomApiOptions = self.options
        headers, sensitive = self._request_headers()
        policy = FetchPolicy(
            schemes=frozenset({"https", "http"} if opts.allow_http else {"https"}),
            allow_private_hosts=frozenset(opts.allow_private_hosts),
            timeout_seconds=opts.timeout_seconds,
            max_bytes=opts.max_response_bytes,
            accept_content_types=ACCEPTED_TYPES,
            ca_file=opts.ca_file,
        )
        cls = type(self)
        tracer = trace.get_tracer("opencg-ingestion")
        with tracer.start_as_current_span(
            "ingestion.custom_api.fetch", record_exception=False, set_status_on_exception=False
        ) as span:
            response = safe_get(
                opts.url,
                policy,
                headers=headers,
                sensitive_headers=sensitive,
                resolver=cls.resolver,
                inner_backend=cls.inner_backend,
                transport=cls.transport,
            )
            span.set_attribute("http.status_code", response.status_code)
            span.set_attribute("bytes", len(response.content))
            try:
                data = json.loads(response.content, parse_constant=_refuse_constant)
            except (ValueError, RecursionError):
                raise CustomApiError("response is not valid JSON") from None
            records: list[Any] = []
            for index, match in enumerate(self._records.finditer(data)):
                if index >= opts.max_records:
                    raise CustomApiError(
                        f"records selects more than max_records ({opts.max_records}); "
                        "nothing was ingested"
                    )
                records.append(match.obj)
            span.set_attribute("records", len(records))
        return records

    def _list(self) -> None:
        if self._listed:
            return
        records = self._fetch_records()
        secrets = [v for v in self.secrets.values() if len(v) >= MIN_SECRET_CHARS]
        seen: set[str] = set()
        digest: list[tuple[str, str, str]] = []
        for index, record in enumerate(records):
            record_id = self._record_id(record) if isinstance(record, dict) else None
            if record_id is None:
                why = "no usable id"
            elif record_id in seen:
                why = "duplicate id"
            elif any(secret in record_id for secret in secrets):
                # Never let a secret reach ItemRef.uri, the document or the logs.
                why = "its id contains a secret of this source"
            else:
                why = ""
            if why:
                log.warning("skip record %d of source %r: %s", index, self.source.name, why)
                self._invalid += 1
                continue
            seen.add(record_id)
            uri = f"{self.uri_prefix}{quote(record_id, safe='')}"
            document, key, content_hash, revision = self._document(
                index, record, record_id, uri, secrets
            )
            self._refs.append(ItemRef(uri=uri, revision=revision))
            self._docs[uri] = document
            self._keys[uri] = key
            digest.append((uri, content_hash, revision))
        self._cursor = "v1:" + _sha256(_canonical(digest))
        self._listed = True

    def _matches(self, path, record: Any, limit: int) -> list[Any]:
        return [m.obj for m in itertools.islice(path.finditer(record), limit)]

    def _record_id(self, record: dict) -> str | None:
        found = self._matches(self._id_path, record, 2)
        if len(found) != 1:
            return None
        value = found[0]
        if isinstance(value, bool) or not isinstance(value, str | int):
            return None
        text = str(value)
        if not 0 < len(text) <= MAX_ID_CHARS or not text.strip():
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in text) or not _storable(text):
            return None
        return text

    def _first(self, path, record: dict, accept) -> Any:
        if path is None:
            return None
        for match in path.finditer(record):
            value = accept(match.obj)
            if value is not None:
                return value
        return None

    def _document(
        self, index: int, record: dict, record_id: str, uri: str, secrets: list[str]
    ) -> tuple[Document | None, str | None, str, str]:
        """The record's document (or `None` to skip it), key, content hash and revision."""
        name = self.source.name
        found = self._matches(self._body_path, record, MAX_BODY_PARTS + 1)
        raw_body: Any = found[0] if len(found) == 1 else found
        parts = found[0] if len(found) == 1 and isinstance(found[0], list) else found
        body: str | None = None
        if (
            0 < len(parts) <= MAX_BODY_PARTS
            and all(isinstance(p, str) for p in parts)
            and "".join(parts).strip()
        ):
            body = "\n\n".join(parts)
        title = self._first(
            self._title_path,
            record,
            lambda v: v.strip()[:MAX_TITLE_CHARS] if isinstance(v, str) and v.strip() else None,
        )
        title = title or record_id
        key = self._first(self._key_path, record, _label)
        metadata: dict[str, Any] = {}
        too_many = False
        for meta_key, path in self._metadata_paths.items():
            values = self._matches(path, record, MAX_METADATA_MATCHES + 1)
            if len(values) > MAX_METADATA_MATCHES:
                too_many = True
            elif len(values) == 1:
                metadata[meta_key] = values[0]
            elif values:
                metadata[meta_key] = values
        content_hash = _sha256(
            _canonical(
                {"title": title, "body": raw_body, "metadata": metadata, "classification_key": key}
            )
        )
        revision = self._first(self._revision_path, record, _label) or content_hash

        def skip(why: str) -> tuple[None, str | None, str, str]:
            log.warning("skip record %d of source %r: %s", index, name, why)
            return None, key, content_hash, revision

        if body is None:
            return skip("its body is missing, blank or not text")
        if len(body.encode("utf-8", errors="surrogatepass")) > MAX_FILE_BYTES:
            return skip(f"its body is over {MAX_FILE_BYTES} bytes")
        if too_many:
            return skip(f"a metadata field has more than {MAX_METADATA_MATCHES} matches")
        mapped = [record_id, title, body, revision, *(k for k in [key] if k), *_strings(metadata)]
        if not all(_storable(text) for text in mapped):
            return skip("a mapped value has a NUL character or is not valid UTF-8")
        if len(json.dumps(metadata, ensure_ascii=False).encode("utf-8")) > MAX_METADATA_BYTES:
            return skip(f"its metadata is over {MAX_METADATA_BYTES} bytes")
        if any(secret in text for secret in secrets for text in mapped):
            return skip("a mapped value contains a secret of this source")
        document = Document(
            entity_id=stable_entity_id(self.tenant, uri),
            title=title,
            body=body,
            source=NAME,
            source_uri=uri,
            source_revision=revision,
            content_hash=content_hash,
            metadata={"record_id": record_id, **metadata},
        )
        return document, key, content_hash, revision

    # --- the interface ---------------------------------------------------------

    def discover(self) -> list[ItemRef]:
        self._list()
        return list(self._refs)

    def list_changes(self, cursor: str | None) -> ChangeSet:
        self._list()
        if cursor is not None and cursor == self._cursor:
            return ChangeSet(changed=[], cursor=cursor, complete=False)
        # Counted only for a changed listing, so an unchanged poll doesn't count them again.
        record_ingestion_skip(connector=NAME, reason="unsupported", count=self._invalid)
        return ChangeSet(changed=list(self._refs), cursor=self._cursor, complete=True)

    def fetch(self, ref: ItemRef) -> Document | None:
        self._list()
        return self._docs.get(ref.uri)

    def chunk(self, document: Document) -> ChunkPlan:
        # Always the paragraph chunker: API content is not source code (design D6).
        return ChunkPlan("text", headings=self.options.body_format == "markdown")

    def metadata(self, document: Document) -> DocumentMetadata:
        return DocumentMetadata(
            attributes=dict(document.metadata),
            classification_key=self._keys.get(document.source_uri),
        )

    def close(self) -> None:
        self._docs = {}
        self._refs = []
