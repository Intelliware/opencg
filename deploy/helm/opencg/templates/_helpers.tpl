{{/* Names and labels. */}}
{{- define "opencg.fullname" -}}
{{- if contains "opencg" .Release.Name -}}{{ .Release.Name | trunc 40 | trimSuffix "-" }}{{- else -}}{{ printf "%s-opencg" .Release.Name | trunc 40 | trimSuffix "-" }}{{- end -}}
{{- end -}}

{{- define "opencg.selectorLabels" -}}
app.kubernetes.io/name: opencg
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "opencg.labels" -}}
{{ include "opencg.selectorLabels" . }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
app.kubernetes.io/version: {{ .root.Chart.AppVersion | quote }}
helm.sh/chart: {{ printf "%s-%s" .root.Chart.Name .root.Chart.Version }}
{{- end -}}

{{/* Image of an openCG service: <registry>/opencg/<name>:<tag>. No default registry (design D1). */}}
{{- define "opencg.image" -}}
{{- $reg := required "global.imageRegistry is required: the chart has no default registry" .root.Values.global.imageRegistry -}}
{{ printf "%s/opencg/%s:%s" (trimSuffix "/" $reg) .name (default .root.Chart.AppVersion .root.Values.global.imageTag) }}
{{- end -}}

{{/* In-cluster service URLs. */}}
{{- define "opencg.url" -}}
{{- $p := dict "pipeline" 8000 "ingestion" 8100 "opa" 8181 "mcp-server" 8080 "admin-ui" 3000 -}}
{{ printf "http://%s-%s:%d" (include "opencg.fullname" .root) .name (get $p .name | int) }}
{{- end -}}

{{/* Forced settings: literals, no value changes them (design D3). */}}
{{- define "opencg.forcedEnv" -}}
- { name: OPENCG__ENVIRONMENT, value: "production" }
- { name: OPENCG__AUTH__MODE, value: "oidc" }
- { name: OPENCG__BIND_ADDRESS, value: "0.0.0.0" }
{{- end -}}

{{- define "opencg.oidcEnv" -}}
- name: OPENCG__AUTH__OIDC__ISSUER
  value: {{ .Values.oidc.issuer | quote }}
{{- with .Values.oidc.audience }}
- name: OPENCG__AUTH__OIDC__AUDIENCE
  value: {{ . | quote }}
{{- end }}
{{- with .Values.oidc.internalUrl }}
- name: OPENCG__AUTH__OIDC__INTERNAL_URL
  value: {{ . | quote }}
{{- end }}
{{- end -}}

{{/* A Secret-backed env var, omitted when the reference is empty. Args: name, ref. */}}
{{- define "opencg.secretEnv" -}}
{{- if .ref.existingSecret }}
- name: {{ .name }}
  valueFrom:
    secretKeyRef:
      name: {{ .ref.existingSecret | quote }}
      key: {{ required (printf "%s: key is required" .label) .ref.key | quote }}
      optional: false
{{- end }}
{{- end -}}

{{/* OTLP export is off unless telemetry.otlpEndpoint is set. Not for the admin UI (design D3). */}}
{{- define "opencg.otelEnv" -}}
- name: OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ default "none" .Values.telemetry.otlpEndpoint | quote }}
{{- end -}}

{{/* `settings` for one service, checked (design D3). Args: root, svc (values key). */}}
{{- define "opencg.settingsEnv" -}}
{{- $root := .root -}}{{- $svc := .svc -}}
{{- $values := index $root.Values.settings $svc | default dict -}}
{{- $allow := (index ($root.Files.Get "files/env-allow.yaml" | fromYaml) $svc) | default list -}}
{{- $managed := include "opencg.managed" $root | fromYaml -}}
{{- $forced := list "OPENCG__ENVIRONMENT" "OPENCG__AUTH__MODE" "OPENCG__BIND_ADDRESS" -}}
{{- $forbidden := list "OPENCG__AUTH__API_KEYS_FILE" "OPENCG__MCP__HTTP_TOKEN" "OPENCG__MCP__OAUTH_PASSWORD" "OPENCG__MCP__STDIO_TOKEN" "OPENCG__ADMIN_UI__PASSWORD" "OPENCG__ADMIN_UI__TEST_ROUTES" -}}
{{- range $k, $v := $values -}}
{{- $w := printf "settings.%s.%s" $svc $k -}}
{{- if not (hasPrefix "OPENCG__" $k) -}}{{- fail (printf "%s: setting names must start with OPENCG__" $w) -}}{{- end -}}
{{- if has $k $forced -}}{{- fail (printf "%s: %s is forced by the chart and cannot be set" $w $k) -}}{{- end -}}
{{- if or (has $k $forbidden) (hasPrefix "OPENCG__IDENTITY__" $k) (contains "KEYCLOAK" $k) (hasPrefix "OPENCG__KC_" $k) -}}{{- fail (printf "%s: %s must never be set on Kubernetes (API keys, stopgap logins and caller identity are refused)" $w $k) -}}{{- end -}}
{{- if hasKey $managed $k -}}{{- fail (printf "%s: %s is managed by %s; set that instead" $w $k (get $managed $k)) -}}{{- end -}}
{{- if or (regexMatch "(^|_)(PASSWORD|SECRET|TOKEN|API_KEY)$" $k) (regexMatch "^OPENCG__(POSTGRES|QDRANT|VALKEY)__URL$" $k) -}}{{- fail (printf "%s: %s looks like a secret; the chart takes secrets only from existing Secrets" $w $k) -}}{{- end -}}
{{- if not (has $k $allow) -}}{{- fail (printf "%s: %s is not read by the %s service" $w $k $svc) -}}{{- end -}}
{{- if hasPrefix "dev-only-" (toString $v) -}}{{- fail (printf "%s: a public dev-only-* value is not allowed" $w) -}}{{- end }}
- name: {{ $k }}
  value: {{ toString $v | quote }}
{{- end -}}
{{- end -}}

{{/* Python services run with a read-only root filesystem and need a cache under /tmp. */}}
{{- define "opencg.pythonEnv" -}}
- { name: HOME, value: /tmp }
- { name: UV_CACHE_DIR, value: /tmp/uv-cache }
{{- end -}}

{{/* Pod and container hardening (design D10). Arg: uid. */}}
{{- define "opencg.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: {{ . }}
runAsGroup: {{ . }}
fsGroup: {{ . }}
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "opencg.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
runAsNonRoot: true
capabilities:
  drop: [ALL]
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{/* Everything a values file must give, checked at render time. */}}
{{- define "opencg.validate" -}}
{{- $v := .Values -}}
{{- $_ := required "global.imageRegistry is required: the chart has no default registry" $v.global.imageRegistry -}}
{{- $_ := required "oidc.issuer is required (an https OIDC issuer URL)" $v.oidc.issuer -}}
{{- $_ := required "mcpServer.publicUrl is required (https)" $v.mcpServer.publicUrl -}}
{{- $_ := required "adminUi.publicUrl is required (https)" $v.adminUi.publicUrl -}}
{{- $_ := required "adminUi.oidc.clientId is required" $v.adminUi.oidc.clientId -}}
{{- $_ := required "embeddings.baseUrl is required" $v.embeddings.baseUrl -}}
{{- $_ := required "postgres.urlSecret.existingSecret is required" $v.postgres.urlSecret.existingSecret -}}
{{- $_ := required "qdrant.urlSecret.existingSecret is required" $v.qdrant.urlSecret.existingSecret -}}
{{- $_ := required "valkey.urlSecret.existingSecret is required" $v.valkey.urlSecret.existingSecret -}}
{{- $_ := required "adminUi.oidc.clientSecret.existingSecret is required" $v.adminUi.oidc.clientSecret.existingSecret -}}
{{- if $v.ingress.enabled -}}{{- $_ := required "ingress.tls.secretName is required when ingress.enabled is true" $v.ingress.tls.secretName -}}{{- end -}}
{{- range $k, $r := dict "pipeline" $v.pipeline.resources "ingestion" $v.ingestion.resources "mcpServer" $v.mcpServer.resources "adminUi" $v.adminUi.resources "opa" $v.opa.resources "schema" $v.schema.resources -}}
{{- if not (and $r.requests $r.limits) -}}{{- fail (printf "%s.resources must set both requests and limits" $k) -}}{{- end -}}
{{- end -}}
{{- range $svc := list "pipeline" "ingestion" "mcpServer" "adminUi" -}}
{{- $_ := include "opencg.settingsEnv" (dict "root" $ "svc" $svc) -}}
{{- end -}}
{{- end -}}

{{/* A podSelector peer for one of the release's own components. */}}
{{- define "opencg.peer" -}}
- podSelector:
    matchLabels:
      app.kubernetes.io/name: opencg
      app.kubernetes.io/instance: {{ .root.Release.Name }}
      app.kubernetes.io/component: {{ .component }}
{{- end -}}
