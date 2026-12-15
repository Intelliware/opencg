"""Ossie documents: versions, validation and the mapping (`graph/ossie.py`)."""

from __future__ import annotations

import json

import pytest
from opencg_pipeline.graph import ossie
from opencg_pipeline.graph.ossie import OssieDocumentError, plan_import

DEV = """
version: 0.3.0.dev0
name: sales_analytics
description: Sales and customer analytics
datasets:
  - name: orders
    source: sales.public.orders
    description: Customer orders
    ai_context:
      synonyms: [purchases, sales]
    fields:
      - name: order_id
        expression: {sql: order_id}
      - name: customer_id
        expression: {sql: customer_id}
      - name: order_date
        display_name: Order date
        description: Date the order was placed
        expression: {sql: order_date}
        ai_context:
          synonyms: ["purchase date", "Order date"]
      - name: amount
        expression: {sql: amount}
    metrics:
      - name: total_amount
        expression: {sql: "SUM(amount) + SUM(source.discount) + COUNT(nothing_declared)"}
  - name: customers
    source: sales.public.customers
    fields:
      - name: id
        expression: {sql: id}
      - name: email
        expression: {sql: email}
relationships:
  - name: orders_to_customers
    from: orders
    to: customers
    from_columns: [customer_id]
    to_columns: [id]
  - name: customers_to_orders
    from: customers
    to: orders
    from_columns: [id]
    to_columns: [customer_id]
    cardinality: OneToMany
metrics:
  - name: revenue_per_customer
    description: Average revenue per customer
    expression:
      sql: "SUM(Orders.Amount) / COUNT(DISTINCT customers.id) -- 'orders.order_id'"
nonportable_extensions:
  - vendor_name: DBT
    data: {project_name: sales}
"""

RELEASED = """
version: "0.1.1"
semantic_model:
  - name: retail
    datasets:
      - name: store_sales
        source: tpcds.public.store_sales
        fields:
          - name: ss_net_paid
            expression:
              dialects:
                - dialect: SNOWFLAKE
                  expression: ss_net_paid::number
                - dialect: ANSI_SQL
                  expression: ss_net_paid
    metrics:
      - name: total_sales
        expression:
          dialects:
            - dialect: ANSI_SQL
              expression: SUM(store_sales.ss_net_paid)
    custom_extensions:
      - vendor_name: COMMON
        data: "{}"
"""


def _errors(text: str) -> list[dict[str, str]]:
    with pytest.raises(OssieDocumentError) as exc:
        plan_import(text)
    assert exc.value.code == "invalid_ossie_document"
    return exc.value.errors


def _edges(plan) -> set[tuple[str, str, str]]:
    return {(e.from_key, e.type, e.to_key) for e in plan.edges}


def test_dev_document_maps_datasets_fields_and_metrics():
    plan = plan_import(DEV)
    assert plan.version == "0.3.0.dev0"
    assert plan.model == "sales_analytics"
    assert plan.source_uri == "ossie://sales_analytics"
    by_key = {c.key: c for c in plan.concepts}
    assert [c.key for c in plan.concepts if c.element == "dataset"] == ["orders", "customers"]
    assert by_key["orders.order_date"].element == "field"
    assert by_key["orders.order_date"].description == "Date the order was placed"
    # The display name, then synonyms, deduplicated by dedupe key.
    assert by_key["orders.order_date"].aliases == ("Order date", "purchase date")
    assert by_key["orders"].aliases == ("purchases", "sales")
    assert by_key["orders.total_amount"].element == "metric"
    assert by_key["revenue_per_customer"].element == "metric"
    assert by_key["revenue_per_customer"].path == "metrics/revenue_per_customer"
    assert plan.counts == {"datasets": 2, "fields": 6, "metrics": 2, "relationships": 2}


def test_fields_and_dataset_metrics_are_defined_in_their_dataset():
    edges = _edges(plan_import(DEV))
    assert ("orders.order_date", "defined_in", "orders") in edges
    assert ("customers.email", "defined_in", "customers") in edges
    assert ("orders.total_amount", "defined_in", "orders") in edges
    assert not any(f == "revenue_per_customer" and t == "defined_in" for f, t, _ in edges)


def test_relationship_direction_follows_cardinality():
    plan = plan_import(DEV)
    refs = [e for e in plan.edges if e.type == "references"]
    # ManyToOne by default runs from -> to; OneToMany runs to -> from.
    assert [(e.from_key, e.to_key) for e in refs] == [
        ("orders", "customers"),
        ("orders", "customers"),
    ]
    assert [e.span for e in refs] == [
        "relationships/orders_to_customers",
        "relationships/customers_to_orders",
    ]


def test_one_to_one_runs_from_to():
    doc = DEV.replace("    cardinality: OneToMany", "    cardinality: OneToOne")
    refs = [(e.from_key, e.to_key) for e in plan_import(doc).edges if e.type == "references"]
    assert refs == [("orders", "customers"), ("customers", "orders")]


def test_metrics_use_the_declared_fields_they_name():
    uses = {(f, t) for f, kind, t in _edges(plan_import(DEV)) if kind == "uses"}
    assert uses == {
        # Dataset-scoped: one-part names of its own fields; source.* and
        # undeclared names create nothing.
        ("orders.total_amount", "orders.amount"),
        # Model-scoped: dataset.field, case-insensitive; text in quotes is ignored.
        ("revenue_per_customer", "orders.amount"),
        ("revenue_per_customer", "customers.id"),
    }


def test_referenced_fields_ignores_keywords_and_three_part_names():
    fields = {"orders": {"amount": "orders.amount"}}
    assert ossie.referenced_fields(
        "SUM(orders.amount) + db.orders.amount + SUM(amount)", fields=fields, dataset=None
    ) == ["orders.amount"]
    assert ossie.referenced_fields('SUM("amount") + 1e3', fields=fields, dataset="orders") == []


def test_released_version_maps_the_same_way():
    plan = plan_import(RELEASED)
    assert plan.version == "0.1.1"
    assert plan.model == "retail"
    assert {c.key for c in plan.concepts} == {
        "store_sales",
        "store_sales.ss_net_paid",
        "total_sales",
    }
    # The ANSI_SQL dialect is the primary expression in 0.1.1.
    assert ("total_sales", "uses", "store_sales.ss_net_paid") in _edges(plan)


def test_json_documents_parse():
    doc = json.dumps(
        {"version": "0.3.0.dev0", "name": "m", "datasets": [{"name": "a", "source": "s.a"}]}
    )
    assert [c.key for c in plan_import(doc).concepts] == ["a"]


def test_dev_metric_falls_back_to_the_first_nonportable_dialect():
    doc = """
version: 0.3.0.dev0
name: m
datasets:
  - name: a
    source: s.a
    fields: [{name: x, expression: {sql: x}}]
    metrics:
      - name: total
        expression:
          nonportable_dialects:
            - {dialect: SNOWFLAKE, expression: "SUM(x)"}
"""
    assert ("a.total", "uses", "a.x") in _edges(plan_import(doc))


def test_unsupported_version_is_refused():
    with pytest.raises(OssieDocumentError) as exc:
        plan_import(DEV.replace("version: 0.3.0.dev0", "version: 0.2.0.dev0"))
    assert exc.value.code == "unsupported_version"
    assert "0.1.1" in exc.value.message and "0.3.0.dev0" in exc.value.message


def test_two_models_in_a_released_document_are_refused():
    doc = RELEASED + "  - name: second\n    datasets: [{name: d, source: s.d}]\n"
    errors = _errors(doc)
    assert errors == [{"path": "semantic_model", "message": "must hold exactly one model"}]


def test_a_dev_document_with_a_semantic_model_array_is_refused():
    errors = _errors(DEV + "semantic_model: []\n")
    assert errors[0]["path"] == "semantic_model"


def test_structural_errors_are_listed_with_paths():
    doc = """
version: 0.3.0.dev0
name: m
datasets:
  - name: a
  - name: b
    source: s.b
relationships:
  - name: r
    from: a
    to: nowhere
    from_columns: [x, y]
    to_columns: [z]
    cardinality: ManyToMany
metrics:
  - name: no_expression
"""
    paths = [e["path"] for e in _errors(doc)]
    assert paths == [
        "datasets[0].source",
        "metrics[0].expression",
        "relationships[0].to",
        "relationships[0]",
        "relationships[0].cardinality",
    ]


def test_names_must_be_strings():
    errors = _errors(
        "version: 0.3.0.dev0\nname: m\ndatasets:\n  - name: 2024-01-01\n    source: s\n"
    )
    assert errors == [{"path": "datasets[0].name", "message": "must be a non-empty string"}]


def test_datasets_are_required():
    assert _errors("version: 0.3.0.dev0\nname: m\ndatasets: []\n") == [
        {"path": "datasets", "message": "must be a non-empty list"}
    ]


def test_a_name_clash_is_refused():
    doc = """
version: 0.3.0.dev0
name: m
datasets:
  - {name: revenue, source: s.r}
metrics:
  - {name: Revenue, expression: {sql: "1"}}
"""
    errors = _errors(doc)
    assert errors == [
        {"path": "metrics/Revenue", "message": "maps to the same concept name as datasets/revenue"}
    ]


def test_a_field_and_a_dataset_metric_share_one_namespace():
    doc = """
version: 0.3.0.dev0
name: m
datasets:
  - name: a
    source: s.a
    fields: [{name: x, expression: {sql: x}}]
    metrics: [{name: X, expression: {sql: "SUM(x)"}}]
"""
    assert _errors(doc)[0]["path"] == "datasets[0].metrics[0].name"


def test_yaml_aliases_are_refused():
    doc = """
version: 0.3.0.dev0
name: m
datasets:
  - &d {name: a, source: s.a}
  - *d
"""
    errors = _errors(doc)
    assert "aliases are not allowed" in errors[0]["message"]


def test_invalid_yaml_is_refused():
    assert _errors("version: [unclosed\n")[0]["path"] == ""


def test_the_element_limit(monkeypatch):
    monkeypatch.setattr(ossie, "MAX_ELEMENTS", 3)
    with pytest.raises(OssieDocumentError) as exc:
        plan_import(DEV)
    assert "more than 3 elements" in exc.value.message


def test_aliases_are_capped(monkeypatch):
    monkeypatch.setattr(ossie, "MAX_ALIASES", 1)
    by_key = {c.key: c for c in plan_import(DEV).concepts}
    assert by_key["orders.order_date"].aliases == ("Order date",)


def test_the_uri_is_percent_encoded():
    doc = "version: 0.3.0.dev0\nname: a b/c\ndatasets: [{name: x, source: s}]\n"
    assert plan_import(doc).source_uri == "ossie://a%20b%2Fc"


# --- Expressions, nesting and scalars (code review round 1) ---------------------


def _dev_metric(expression: str, fields: str = "[{name: amount, expression: {sql: amount}}]"):
    return f"""
version: 0.3.0.dev0
name: m
datasets:
  - name: orders
    source: s.orders
    fields: {fields}
    metrics:
      - name: total
        expression: {expression}
"""


def test_a_dataset_metric_resolves_qualified_names_too():
    fields = {"orders": {"amount": "orders.amount"}, "customers": {"id": "customers.id"}}
    assert ossie.referenced_fields(
        "SUM(orders.amount) / COUNT(customers.id)", fields=fields, dataset="orders"
    ) == ["orders.amount", "customers.id"]


def test_comments_and_function_names_create_nothing():
    fields = {"orders": {"amount": "orders.amount", "sum": "orders.sum"}}
    sql = "SUM(1) -- amount\n + /* orders.amount */ 0 + amount (1) + 'it''s -- not a comment'"
    assert ossie.referenced_fields(sql, fields=fields, dataset="orders") == []
    assert ossie.referenced_fields("'--' || amount", fields=fields, dataset="orders") == [
        "orders.amount"
    ]


def test_a_field_named_like_a_function_is_not_used_by_the_call():
    doc = _dev_metric(
        '{sql: "SUM(amount)"}',
        fields="[{name: sum, expression: {sql: s}}, {name: amount, expression: {sql: amount}}]",
    )
    uses = {t for f, kind, t in _edges(plan_import(doc)) if kind == "uses"}
    assert uses == {"orders.amount"}


@pytest.mark.parametrize(
    ("expression", "path"),
    [
        ("{}", "datasets[0].metrics[0].expression"),
        ("{sql: ''}", "datasets[0].metrics[0].expression.sql"),
        ("{sql: 3}", "datasets[0].metrics[0].expression.sql"),
        ("{nonportable_dialects: yes}", "datasets[0].metrics[0].expression.nonportable_dialects"),
        (
            "{nonportable_dialects: [{dialect: X}]}",
            "datasets[0].metrics[0].expression.nonportable_dialects[0].expression",
        ),
        ("not-a-mapping", "datasets[0].metrics[0].expression"),
    ],
)
def test_a_metric_needs_a_readable_expression(expression, path):
    assert path in {e["path"] for e in _errors(_dev_metric(expression))}


def test_a_released_metric_needs_a_dialect_list():
    doc = RELEASED.replace(
        """          dialects:
            - dialect: ANSI_SQL
              expression: SUM(store_sales.ss_net_paid)""",
        "          dialects: 7",
    )
    assert "metrics[0].expression.dialects" in {e["path"] for e in _errors(doc)}


def test_the_released_version_ignores_dataset_metrics():
    doc = RELEASED.replace(
        "        fields:\n",
        "        metrics: [{name: local, expression: {dialects: 7}}]\n        fields:\n",
        1,
    )
    plan = plan_import(doc)
    assert "store_sales.local" not in {c.key for c in plan.concepts}
    assert plan.counts["metrics"] == 1


def test_deep_nesting_is_a_422_not_a_crash():
    doc = "version: 0.3.0.dev0\nname: m\nx: " + "[" * 5000 + "]" * 5000 + "\n"
    errors = _errors(doc)
    assert errors and errors[0]["path"] == ""


def test_an_impossible_timestamp_is_a_422_not_a_crash():
    errors = _errors("version: 0.3.0.dev0\nname: m\nwhen: 2024-13-45\n")
    assert "can't be read" in errors[0]["message"]


def test_relationship_columns_must_not_be_blank():
    doc = DEV.replace("from_columns: [customer_id]", "from_columns: ['  ']")
    assert "relationships[0].from_columns" in {e["path"] for e in _errors(doc)}


# --- Code review round 2 ------------------------------------------------------------


def test_a_quoted_qualifier_never_becomes_a_bare_local_name():
    fields = {"orders": {"amount": "orders.amount"}}
    for sql in ('"other".amount', '"other" . amount', 'SUM("orders"."amount")'):
        assert ossie.referenced_fields(sql, fields=fields, dataset="orders") == [], sql


def test_sql_keywords_are_not_bare_field_names():
    fields = {"orders": {"end": "orders.end", "amount": "orders.amount"}}
    sql = "CASE WHEN amount > 0 THEN amount END"
    assert ossie.referenced_fields(sql, fields=fields, dataset="orders") == ["orders.amount"]
    # Qualified, the same name is a reference.
    assert ossie.referenced_fields("MAX(orders.end)", fields=fields, dataset="orders") == [
        "orders.end"
    ]


def test_a_long_expression_is_scanned_in_one_pass():
    fields = {"orders": {"amount": "orders.amount"}}
    sql = " + ".join(["SUM(amount)"] * 50_000)
    assert ossie.referenced_fields(sql, fields=fields, dataset="orders") == ["orders.amount"]


@pytest.mark.parametrize("value", ['"a\\0b"', '"a\\ud800b"'])
def test_names_postgres_cant_store_are_refused(value):
    doc = DEV.replace("  - name: customers\n", f"  - name: {value}\n", 1)
    assert "datasets[1].name" in {e["path"] for e in _errors(doc)}


def test_a_display_name_longer_than_a_name_is_refused():
    doc = DEV.replace("display_name: Order date", "display_name: " + "x" * 300)
    assert "datasets/orders/fields/order_date.display_name" in {e["path"] for e in _errors(doc)}


def test_comments_between_a_name_and_its_call_or_qualifier_are_skipped():
    fields = {"orders": {"sum": "orders.sum", "amount": "orders.amount"}}
    assert ossie.referenced_fields("SUM /* c */ (1)", fields=fields, dataset="orders") == []
    assert ossie.referenced_fields(
        "orders /* c */ . -- d\n amount", fields=fields, dataset=None
    ) == ["orders.amount"]
    assert ossie.referenced_fields("'a -- b' || amount", fields=fields, dataset="orders") == [
        "orders.amount"
    ]
