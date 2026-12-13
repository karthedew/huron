{{/* The release's resource name, at most 63 characters. */}}
{{- define "huron.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "huron.webName" -}}
{{- printf "%s-web" (include "huron.fullname" . | trunc 59 | trimSuffix "-") -}}
{{- end -}}

{{- define "huron.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/* Selector labels; pass a dict with "root" (the top context) and "component". */}}
{{- define "huron.selectorLabels" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "huron.image" -}}
{{- printf "%s:%s" .Values.image.repository (default .Chart.AppVersion .Values.image.tag) -}}
{{- end -}}

{{- define "huron.webImage" -}}
{{- printf "%s:%s" .Values.web.image.repository (default .Chart.AppVersion .Values.web.image.tag) -}}
{{- end -}}

{{/* huron.yaml: the config value, verbatim. */}}
{{- define "huron.configFile" -}}
{{- range $key := list "database_url" "cache_url" "metrics_token" }}
{{- if hasKey $.Values.config $key -}}
{{- fail (printf "config.%s: keep credentials in Secrets" $key) -}}
{{- end -}}
{{- end -}}
{{- toYaml .Values.config -}}
{{- end -}}

{{- define "huron.pod" -}}
automountServiceAccountToken: false
terminationGracePeriodSeconds: 45
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: {{ .root.Values.topologyKey | quote }}
    whenUnsatisfiable: ScheduleAnyway
    labelSelector:
      matchLabels:
        {{- include "huron.selectorLabels" . | nindent 8 }}
{{- end -}}

{{- define "huron.databaseEnv" -}}
- name: HURON_DATABASE_URL
  valueFrom:
    secretKeyRef:
      name: {{ required "database.existingSecret is required" .Values.database.existingSecret }}
      key: {{ .Values.database.key }}
{{- end -}}

{{- define "huron.containerSecurityContext" -}}
allowPrivilegeEscalation: false
runAsNonRoot: true
capabilities: {drop: ["ALL"]}
seccompProfile: {type: RuntimeDefault}
{{- end -}}

{{/* All images have a read-only root, scratch space and an optional public trust bundle. */}}
{{- define "huron.sharedVolumes" -}}
- name: tmp
  emptyDir: {}
{{- if .existingConfigMap }}
- name: trust-bundle
  configMap:
    name: {{ .existingConfigMap | quote }}
    items:
      - key: {{ .key | quote }}
        path: ca-bundle.crt
{{- end -}}
{{- end -}}

{{- define "huron.sharedMounts" -}}
- name: tmp
  mountPath: /tmp
{{- if .existingConfigMap }}
- name: trust-bundle
  mountPath: /etc/huron-trust
  readOnly: true
{{- end -}}
{{- end -}}

{{- define "huron.trustEnv" -}}
{{- $path := "/etc/huron-trust/ca-bundle.crt" -}}
{{- if ne .component "migrate" }}
- name: {{ ternary "NODE_EXTRA_CA_CERTS" "SSL_CERT_FILE" (eq .component "web") }}
  value: {{ $path }}
{{- end }}
{{- if and .postgres (ne .component "web") }}
- name: PGSSLROOTCERT
  value: {{ $path }}
- name: PGSSLMODE
  value: verify-full
{{- end }}
{{- end -}}
