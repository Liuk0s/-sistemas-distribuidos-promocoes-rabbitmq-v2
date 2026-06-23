"""
MS Promoção — valida e registra promoções recebidas do Gateway.

Consome (valida assinatura do Gateway):
    promocao.recebida  — nova promoção submetida pela loja.

Publica (assinado):
    promocao.publicada — promoção validada para o restante do sistema.
"""
import json
import pika

from crypto_utils import build_envelope, load_private_key, load_public_key, validate_envelope

# ── Configurações ────────────────────────────────────────────────────────────
RABBITMQ_HOST = "localhost"
EXCHANGE      = "Promocoes"
FILA_PROMOCAO = "Fila_Promocao"

# Chave privada usada para assinar os eventos 'promocao.publicada'
PRIVATE_KEY = load_private_key("keys/promocao_private.pem")

# Chave pública do Gateway para validar as mensagens recebidas
GATEWAY_PUB_KEY = load_public_key("keys/gateway_public.pem")

# Registro em memória: { promocao_id: payload } — garante idempotência
promocoes: dict[str, dict] = {}


# ── Callback ─────────────────────────────────────────────────────────────────

def callback(ch, method, _props, body):
    """Valida envelope do Gateway, registra a promoção localmente
    e republica como 'promocao.publicada' assinado.

    Idempotente: ignora promoções com ID já processado.
    """
    try:
        envelope = json.loads(body)
        payload  = validate_envelope(envelope, GATEWAY_PUB_KEY)

        if payload is None:
            print("[MS Promoção] Assinatura inválida. Evento descartado.")
            return

        pid = payload["id"]

        # Idempotência: ignora promoção que já foi processada
        if pid in promocoes:
            print(f"[MS Promoção] Promoção já registrada: {pid}. Ignorando.")
            return

        # Registra localmente antes de publicar (evita re-publicar em falha parcial)
        promocoes[pid] = payload
        print(
            f"[MS Promoção] Promoção registrada: [{payload['categoria']}] "
            f"{payload['titulo']} — R$ {payload['preco']}"
        )

        # Republica com assinatura própria do MS Promoção para os demais consumidores
        envelope_pub = build_envelope(payload, PRIVATE_KEY)
        ch.basic_publish(
            exchange    = EXCHANGE,
            routing_key = "promocao.publicada",
            body        = json.dumps(envelope_pub, ensure_ascii=False),
            # delivery_mode=2 mensagem persistente (sobrevive a restart do broker)
            properties  = pika.BasicProperties(delivery_mode=2),
        )
        print("[MS Promoção] Evento publicado: 'promocao.publicada'")

    except Exception as e:
        print(f"[MS Promoção] Erro: {e}")
    finally:
        # ACK único, sempre enviado (a mensagem não fica requeued indefinidamente)
        ch.basic_ack(delivery_tag=method.delivery_tag)


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    """Inicializa filas, bindings e entra no loop de consumo."""
    conn = pika.BlockingConnection(pika.ConnectionParameters(host=RABBITMQ_HOST))
    ch   = conn.channel()

    ch.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    ch.queue_declare(queue=FILA_PROMOCAO, durable=True)
    ch.queue_bind(exchange=EXCHANGE, queue=FILA_PROMOCAO, routing_key="promocao.recebida")
    ch.basic_qos(prefetch_count=1)
    ch.basic_consume(queue=FILA_PROMOCAO, on_message_callback=callback)

    print("=" * 50)
    print("   MS Promoção — aguardando eventos...")
    print("=" * 50)

    try:
        ch.start_consuming()
    except KeyboardInterrupt:
        print("\n[MS Promoção] Encerrando.")
        conn.close()


if __name__ == "__main__":
    main()
