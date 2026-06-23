"""
MS Ranking — acumula votos, atualiza o score e promove hot deals.

Consome (valida assinatura do Gateway):
    promocao.voto     — voto positivo ou negativo em uma promoção.

Publica (assinado):
    promocao.score    — a cada voto, com o score atual (sobe e desce).
    promocao.destaque — na transição não-hot -> hot (dispara o e-mail).

Score: votos_positivos - votos_negativos
Hot deal: score >= HOT_DEAL_THRESHOLD (padrão: 3).
"""
import json
import pika

from crypto_utils import build_envelope, load_private_key, load_public_key, validate_envelope

# ── Configurações ────────────────────────────────────────────────────────────
RABBITMQ_HOST = "localhost"
EXCHANGE      = "Promocoes"
FILA_RANKING  = "Fila_Ranking"

# Chave privada usada para assinar 'promocao.score' e 'promocao.destaque'
PRIVATE_KEY = load_private_key("keys/ranking_private.pem")

# Chave pública do Gateway para validar votos recebidos
GATEWAY_PUB_KEY = load_public_key("keys/gateway_public.pem")

# Score mínimo (positivos - negativos) para promover a promoção como hot deal
HOT_DEAL_THRESHOLD = 3

# Estado interno dos votos:
# { promocao_id: { 'positivo': int, 'negativo': int, 'titulo': str, 'categoria': str } }
votos: dict[str, dict] = {}

# IDs das promoções que estão hot deal no momento (entram ao subir, saem ao cair)
hot_deals: set[str] = set()


# ── Publicação ───────────────────────────────────────────────────────────────

def publicar(ch, routing_key: str, payload: dict):
    """Assina o payload e publica no exchange com a routing key especificada."""
    envelope = build_envelope(payload, PRIVATE_KEY)
    ch.basic_publish(
        exchange    = EXCHANGE,
        routing_key = routing_key,
        body        = json.dumps(envelope, ensure_ascii=False),
        # delivery_mode=2 mensagem persistente (sobrevive a restart do broker)
        properties  = pika.BasicProperties(delivery_mode=2),
    )


# ── Callback ─────────────────────────────────────────────────────────────────

def callback(ch, method, _props, body):
    """Valida envelope do Gateway, atualiza contadores, publica 'promocao.score'
    a cada voto e 'promocao.destaque' na transição para hot deal.
    """
    try:
        envelope = json.loads(body)
        payload  = validate_envelope(envelope, GATEWAY_PUB_KEY)

        if payload is None:
            print("[MS Ranking] Assinatura inválida. Evento descartado.")
            return

        pid       = payload["promocao_id"]
        voto      = payload["voto"]                     # "positivo" | "negativo"
        titulo    = payload.get("titulo", pid)
        categoria = payload.get("categoria", "geral")

        # Inicializa contadores na primeira aparição da promoção
        if pid not in votos:
            votos[pid] = {
                "positivo":  0,
                "negativo":  0,
                "titulo":    titulo,
                "categoria": categoria,
            }

        votos[pid][voto] += 1
        score = votos[pid]["positivo"] - votos[pid]["negativo"]

        print(
            f"[MS Ranking] Voto '{voto}' para '{titulo}' | "
            f"+{votos[pid]['positivo']} / -{votos[pid]['negativo']} | Score: {score}"
        )

        # Estado de hot deal antes e depois deste voto
        era_hot = pid in hot_deals
        eh_hot  = score >= HOT_DEAL_THRESHOLD
        if eh_hot:
            hot_deals.add(pid)
        else:
            hot_deals.discard(pid)

        # Avisa o Gateway do score atual a cada voto (sobe e desce)
        # Novo
        publicar(ch, "promocao.score", {
            "promocao_id": pid,
            "titulo":      titulo,
            "categoria":   categoria,
            "score":       score,
            "hot_deal":    eh_hot,
        })

        # Destaque apenas na hora em que vira hot deal (dispara o e-mail)
        if eh_hot and not era_hot:
            publicar(ch, "promocao.destaque", {
                "promocao_id": pid,
                "titulo":      titulo,
                "categoria":   categoria,
                "score":       score,
            })
            print(f"[MS Ranking] HOT DEAL! '{titulo}' (score {score}) -> 'promocao.destaque'")

    except Exception as e:
        print(f"[MS Ranking] Erro: {e}")
    finally:
        ch.basic_ack(delivery_tag=method.delivery_tag)


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    """Inicializa filas, bindings e entra no loop de consumo."""
    conn = pika.BlockingConnection(pika.ConnectionParameters(host=RABBITMQ_HOST))
    ch   = conn.channel()

    ch.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    ch.queue_declare(queue=FILA_RANKING, durable=True)
    ch.queue_bind(exchange=EXCHANGE, queue=FILA_RANKING, routing_key="promocao.voto")
    ch.basic_qos(prefetch_count=1)
    ch.basic_consume(queue=FILA_RANKING, on_message_callback=callback)

    print("=" * 50)
    print(f"  MS Ranking — aguardando votos (hot deal ≥ {HOT_DEAL_THRESHOLD})...")
    print("=" * 50)

    try:
        ch.start_consuming()
    except KeyboardInterrupt:
        print("\n[MS Ranking] Encerrando.")
        conn.close()


if __name__ == "__main__":
    main()
