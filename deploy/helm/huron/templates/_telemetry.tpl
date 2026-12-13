{{/* Existing deployments share a Secret. An explicit empty string disables worker scrapes. */}}
{{- define "huron.workerMetricsSecret" -}}
{{- if hasKey .Values.worker "metricsSecret" -}}
{{- .Values.worker.metricsSecret -}}
{{- else -}}
{{- .Values.metricsSecret -}}
{{- end -}}
{{- end -}}

{{- define "huron.telemetryEnv" -}}
{{- $otel := .Values.telemetry -}}
{{- if or $otel.traces $otel.logs -}}
{{- if not $otel.endpoint -}}
  {{- fail "set telemetry.endpoint to export traces or logs" -}}
{{- end -}}
{{- if gt (int (trimPrefix ":" (regexFind ":[0-9]+$" $otel.endpoint))) 65535 -}}
  {{- fail "telemetry.endpoint requires a port from 1 through 65535" -}}
{{- end -}}
{{- if and $otel.logs (ne .Values.config.log_format "json") -}}
  {{- fail "set config.log_format to json to export logs" -}}
{{- end -}}
{{- if and $otel.headersSecret (not (hasPrefix "https://" $otel.endpoint)) -}}
  {{- fail "use an https:// endpoint for telemetry.headersSecret" -}}
{{- end -}}
- name: HURON_TELEMETRY_ENABLED
  value: "true"
- name: OTEL_SERVICE_NAME
  value: huron-api
- name: OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ $otel.endpoint | quote }}
- name: OTEL_EXPORTER_OTLP_PROTOCOL
  value: http/json
- name: OTEL_TRACES_EXPORTER
  value: {{ ternary "otlp" "none" $otel.traces }}
- name: OTEL_TRACES_SAMPLER_ARG
  value: {{ $otel.sampleRatio | quote }}
- name: OTEL_LOGS_EXPORTER
  value: {{ ternary "otlp" "none" $otel.logs }}
{{- with $otel.headersSecret }}
- name: OTEL_EXPORTER_OTLP_HEADERS
  valueFrom:
    secretKeyRef: {name: {{ . | quote }}, key: OTEL_EXPORTER_OTLP_HEADERS}
{{- end }}
{{- end }}
{{- end -}}
