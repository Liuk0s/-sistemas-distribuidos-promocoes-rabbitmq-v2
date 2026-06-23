"""
MS Notificação — envia e-mails à loja e repassa notificações ao Gateway.

Consome (valida assinatura):
    promocao.publicada — assinado pelo MS Promoção.
    promocao.destaque  — assinado pelo MS Ranking.

Publica (assinado):
    promocao.categoria — notificação consumida pelo Gateway para o SSE.

Integra-se à API externa Resend para envio de e-mail. Sem a variável
RESEND_API_KEY definida, o envio é apenas simulado no terminal.
"""
import os
import json
import pika
import requests

from crypto_utils import build_envelope, load_private_key, load_public_key, validate_envelope

# ── Configurações ────────────────────────────────────────────────────────────
RABBITMQ_HOST    = "localhost"
EXCHANGE         = "Promocoes"
FILA_NOTIFICACAO = "Fila_Notificacao"

# Chave privada usada para assinar 'promocao.categoria'
PRIVATE_KEY = load_private_key("keys/notificacao_private.pem")

# Chave pública do MS Promoção (valida 'promocao.publicada')
PROMOCAO_PUB_KEY = load_public_key("keys/promocao_public.pem")

# Chave pública do MS Ranking (valida 'promocao.destaque')
RANKING_PUB_KEY  = load_public_key("keys/ranking_public.pem")

# Configuração da API externa de e-mail (Resend)
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_FROM    = os.environ.get("RESEND_FROM", "Promocoes <onboarding@resend.dev>")

# id da promoção -> e-mail da loja (preenchido quando a promoção é publicada)
emails: dict[str, str] = {}


# ── E-mail (API externa Resend) ──────────────────────────────────────────────

def enviar_email(destinatario: str, assunto: str, corpo_html: str):
    """Envia e-mail via Resend. Sem RESEND_API_KEY, apenas simula no terminal."""
    if destinatario == "":
        print("[MS Notificação] Promoção sem e-mail de loja. Envio ignorado.")
        return

    if RESEND_API_KEY == "":
        print(f"[MS Notificação] (SIMULADO) E-mail para {destinatario}: {assunto}")
        return

    try:
        resposta = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {RESEND_API_KEY}"},
            json={"from": RESEND_FROM, "to": [destinatario], "subject": assunto, "html": corpo_html},
            timeout=10,
        )
        print(f"[MS Notificação] E-mail para {destinatario} (status {resposta.status_code})")
    except Exception as e:
        print(f"[MS Notificação] Erro no envio de e-mail: {e}")


# ── Publicação ───────────────────────────────────────────────────────────────

def publicar_categoria(ch, notif: dict):
    """Assina a notificação e publica em 'promocao.categoria' (consumido pelo Gateway)."""
    envelope = build_envelope(notif, PRIVATE_KEY)
    ch.basic_publish(
        exchange    = EXCHANGE,
        routing_key = "promocao.categoria",
        body        = json.dumps(envelope, ensure_ascii=False),
        # delivery_mode=2 mensagem persistente (sobrevive a restart do broker)
        properties  = pika.BasicProperties(delivery_mode=2),
    )
    print(f"[MS Notificação] Evento publicado: 'promocao.categoria' ({notif['categoria']})")


# ── Callback ─────────────────────────────────────────────────────────────────

def callback(ch, method, _props, body):
    """Valida o envelope conforme o produtor esperado, envia e-mail à loja e,
    no caso de promoção publicada, repassa a notificação ao Gateway (SSE).
    """
    routing_key = method.routing_key

    try:
        envelope = json.loads(body)

        # Seleciona a chave pública correta conforme o produtor esperado
        if routing_key == "promocao.publicada":
            pub_key = PROMOCAO_PUB_KEY
        elif routing_key == "promocao.destaque":
            pub_key = RANKING_PUB_KEY
        else:
            # Routing key inesperada — binding incorreto ou bug no broker
            print(f"[MS Notificação] Routing key inesperada: '{routing_key}'. Descartado.")
            return

        payload = validate_envelope(envelope, pub_key)

        if payload is None:
            print(f"[MS Notificação] Assinatura inválida em '{routing_key}'. Descartado.")
            return

        if routing_key == "promocao.publicada":
            # Guarda o e-mail da loja e avisa que a promoção foi aprovada
            emails[payload["id"]] = payload.get("email", "")
            enviar_email(
                emails[payload["id"]],
                f"Promoção aprovada: {payload['titulo']}",
                f"<p>Sua promoção <b>{payload['titulo']}</b> foi publicada.</p>",
            )

            # Evento para o Gateway repassar aos interessados via SSE
            notif = {
                "tipo":        "nova_promocao",
                "promocao_id": payload["id"],
                "titulo":      payload["titulo"],
                "categoria":   payload.get("categoria", "geral"),
                "descricao":   payload.get("descricao", ""),
                "preco":       payload.get("preco", ""),
            }
            print(f"[MS Notificação] Nova promoção em '{notif['categoria']}': {payload['titulo']}")
            publicar_categoria(ch, notif)

        elif routing_key == "promocao.destaque":
            # Promoção virou hot deal: e-mail para a loja responsável
            destinatario = emails.get(payload["promocao_id"], "")
            enviar_email(
                destinatario,
                f"Sua promoção virou HOT DEAL: {payload['titulo']}",
                f"<p><b>{payload['titulo']}</b> atingiu score {payload.get('score')}.</p>",
            )

    except Exception as e:
        print(f"[MS Notificação] Erro: {e}")
    finally:
        ch.basic_ack(delivery_tag=method.delivery_tag)


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    """Inicializa filas, bindings e entra no loop de consumo."""
    conn = pika.BlockingConnection(pika.ConnectionParameters(host=RABBITMQ_HOST))
    ch   = conn.channel()

    ch.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    ch.queue_declare(queue=FILA_NOTIFICACAO, durable=True)

    # Vincula à promoção publicada (MS Promoção) e a destaques (MS Ranking)
    ch.queue_bind(exchange=EXCHANGE, queue=FILA_NOTIFICACAO, routing_key="promocao.publicada")
    ch.queue_bind(exchange=EXCHANGE, queue=FILA_NOTIFICACAO, routing_key="promocao.destaque")

    ch.basic_qos(prefetch_count=1)
    ch.basic_consume(queue=FILA_NOTIFICACAO, on_message_callback=callback)

    print("=" * 50)
    print("  MS Notificação — aguardando eventos...")
    print("=" * 50)
    if RESEND_API_KEY == "":
        print("  (sem RESEND_API_KEY: e-mails serão simulados no terminal)")

    try:
        ch.start_consuming()
    except KeyboardInterrupt:
        print("\n[MS Notificação] Encerrando.")
        conn.close()


if __name__ == "__main__":
    main()
