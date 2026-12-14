{{/*
Settings the chart sets itself, each with the value that manages it (design D3).
`settings` may never override these; `make check-chart` fails if a name a
template sets is missing here. One `NAME: hint` per line: check-chart reads them.
*/}}
{{- define "opencg.managed" -}}
OPENCG__AUTH__OIDC__ISSUER: oidc.issuer
OPENCG__AUTH__OIDC__AUDIENCE: oidc.audience
OPENCG__AUTH__OIDC__INTERNAL_URL: oidc.internalUrl
OPENCG__MCP__PUBLIC_URL: mcpServer.publicUrl
OPENCG__MCP__PORT: the chart
OPENCG__ADMIN_UI__PUBLIC_URL: adminUi.publicUrl
OPENCG__ADMIN_UI__OIDC__CLIENT_ID: adminUi.oidc.clientId
OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET: adminUi.oidc.clientSecret
OPENCG__OPA__URL: the chart
OPENCG__PIPELINE__URL: the chart
OPENCG__INGESTION__URL: the chart
OPENCG__OLLAMA__BASE_URL: embeddings.baseUrl
OPENCG__OLLAMA__EMBEDDING_MODEL: embeddings.model
OPENCG__OLLAMA__API_KEY: embeddings.apiKeySecret
OPENCG__PROVIDERS__CHAT__API_KEY: extraction.apiKeySecret
OPENCG__POSTGRES__URL: postgres.urlSecret
OPENCG__QDRANT__URL: qdrant.urlSecret
OPENCG__VALKEY__URL: valkey.urlSecret
OPENCG__TELEMETRY__OTLP_ENDPOINT: telemetry.otlpEndpoint
{{- end -}}
