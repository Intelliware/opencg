{{/*
One Deployment, its ServiceAccount, Service and (for replicas > 1) PodDisruptionBudget.
Args: root, component, image, uid, port, replicas, resources, env (YAML list text),
live, ready, strategy, and optional command, mounts, volumes (YAML list text), scrape.
Hardening is not optional here (design D10); /tmp is always an emptyDir.
*/}}
{{- define "opencg.workload" -}}
{{- $root := .root -}}
{{- $name := printf "%s-%s" (include "opencg.fullname" $root) .component -}}
{{- $ctx := dict "root" $root "component" .component -}}
apiVersion: v1
kind: ServiceAccount
metadata:
  name: {{ $name }}
  labels: {{- include "opencg.labels" $ctx | nindent 4 }}
automountServiceAccountToken: false
---
apiVersion: v1
kind: Service
metadata:
  name: {{ $name }}
  labels: {{- include "opencg.labels" $ctx | nindent 4 }}
spec:
  type: ClusterIP
  selector: {{- include "opencg.selectorLabels" $ctx | nindent 4 }}
  ports:
    - name: http
      port: {{ .port }}
      targetPort: http
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ $name }}
  labels: {{- include "opencg.labels" $ctx | nindent 4 }}
spec:
  replicas: {{ .replicas }}
  strategy:
    type: {{ .strategy | default "RollingUpdate" }}
  selector:
    matchLabels: {{- include "opencg.selectorLabels" $ctx | nindent 6 }}
  template:
    metadata:
      labels: {{- include "opencg.selectorLabels" $ctx | nindent 8 }}
      {{- if or .checksum (and .scrape $root.Values.metrics.scrapeAnnotations) }}
      annotations:
        {{- with .checksum }}
        checksum/files: {{ . }}
        {{- end }}
        {{- if and .scrape $root.Values.metrics.scrapeAnnotations }}
        prometheus.io/scrape: "true"
        prometheus.io/port: {{ .port | quote }}
        prometheus.io/path: /metrics
        {{- end }}
      {{- end }}
    spec:
      serviceAccountName: {{ $name }}
      automountServiceAccountToken: false
      {{- with $root.Values.global.imagePullSecrets }}
      imagePullSecrets: {{- toYaml . | nindent 8 }}
      {{- end }}
      securityContext: {{- include "opencg.podSecurityContext" .uid | nindent 8 }}
      containers:
        - name: {{ .component }}
          image: {{ .image | quote }}
          {{- with .command }}
          command: {{- . | nindent 12 }}
          {{- end }}
          ports:
            - { name: http, containerPort: {{ .port }} }
          env: {{- .env | nindent 12 }}
          livenessProbe:
            httpGet: { path: {{ .live }}, port: http }
            initialDelaySeconds: 10
            periodSeconds: 15
          readinessProbe:
            httpGet: { path: {{ .ready }}, port: http }
            periodSeconds: 10
          resources: {{- toYaml .resources | nindent 12 }}
          securityContext: {{- include "opencg.containerSecurityContext" . | nindent 12 }}
          volumeMounts:
            - { name: tmp, mountPath: /tmp }
            {{- with .mounts }}
            {{- . | nindent 12 }}
            {{- end }}
      volumes:
        - name: tmp
          emptyDir: { sizeLimit: 1Gi }
        {{- with .volumes }}
        {{- . | nindent 8 }}
        {{- end }}
{{- if gt (int .replicas) 1 }}
---
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: {{ $name }}
  labels: {{- include "opencg.labels" $ctx | nindent 4 }}
spec:
  maxUnavailable: 1
  selector:
    matchLabels: {{- include "opencg.selectorLabels" $ctx | nindent 6 }}
{{- end }}
{{- end -}}
