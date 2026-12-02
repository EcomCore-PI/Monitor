#!/bin/bash
set -e

TIPO="${TIPO_MONITOR:-geral}"
export COLETAR_METRICAS=true

case "$TIPO" in
  none|off|painel)
    echo "[MONITOR] Modo somente painel web (coleta desativada nesta instância)."
    ;;
  *)
    echo "[MONITOR] Tipo de monitor configurado: $TIPO"
    ;;
esac

exec python -u servidor.py
