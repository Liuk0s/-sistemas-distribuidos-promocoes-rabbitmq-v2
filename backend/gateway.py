"""
MS Gateway — API REST + SSE do sistema.

Publica (assinado):
    promocao.recebida — nova promoção submetida pela loja.
    promocao.voto     — voto em promoção existente.

Consome:
    promocao.publicada — MS Promoção  (mantém a lista local de promoções).
    promocao.categoria — MS Notificação (repassa via SSE aos interessados).
    promocao.destaque  — MS Ranking   (hot deal, repassa via SSE).
    promocao.score     — MS Ranking   (atualiza o score na lista local).

Endpoints REST (consumidos pelo frontend):
    GET    /api/promocoes                 lista promoções publicadas
    POST   /api/promocoes                 cadastra promoção (loja)
    POST   /api/promocoes/<id>/voto       vota (positivo/negativo)
    GET    /api/interesses/<client_id>    lista categorias seguidas
    POST   /api/interesses                segue categoria
    DELETE /api/interesses                cancela categoria
    GET    /api/stream/<client_id>        conexão SSE
"""
import json
import time
import uuid
import queue
import threading

import pika
from flask import Flask, request, jsonify, Response
from flask_cors import CORS

from crypto_utils import build_envelope, load_private_key, load_public_key, validate_envelope

# ── Configurações ────────────────────────────────────────────────────────────
RABBITMQ_HOST = "localhost"
EXCHANGE      = "Promocoes"
FILA_GATEWAY  = "Fila_Gateway"

# Chave privada usada para assinar todos os eventos publicados por este serviço
PRIVATE_KEY = load_private_key("keys/gateway_private.pem")

# Chaves públicas dos serviços cujos eventos este Gateway valida
PROMOCAO_PUB_KEY    = load_public_key("keys/promocao_public.pem")
RANKING_PUB_KEY     = load_public_key("keys/ranking_public.pem")
NOTIFICACAO_PUB_KEY = load_public_key("keys/notificacao_public.pem")

# ── Estado em memória ────────────────────────────────────────────────────────
promocoes:  dict = {}   # id -> dados da promoção publicada
clientes:   dict = {}   # client_id -> fila (queue.Queue) da conexão SSE
interesses: dict = {}   # client_id -> set de categorias seguidas
historico:  list = []   # últimas notificações, reenviadas ao conectar/seguir

# Lock para acesso thread-safe ao estado compartilhado
# (o consumidor roda em thread própria e o Flask atende cada request em outra)
lock = threading.Lock()

app = Flask(__name__)
CORS(app)


# ── Helpers de conexão ───────────────────────────────────────────────────────

def nova_conexao() -> tuple:
    """Abre conexão com o RabbitMQ e declara o exchange principal."""
    conn = pika.BlockingConnection(pika.ConnectionParameters(host=RABBITMQ_HOST))
    ch   = conn.channel()
    ch.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    return conn, ch


# ── Funções de publicação ────────────────────────────────────────────────────

def publicar_evento(routing_key: str, payload: dict):
    """Assina e publica um evento. Abre conexão própria porque o Flask atende
    cada requisição em uma thread diferente."""
    conn, ch = nova_conexao()
    envelope = build_envelope(payload, PRIVATE_KEY)
    ch.basic_publish(
        exchange    = EXCHANGE,
        routing_key = routing_key,
        body        = json.dumps(envelope, ensure_ascii=False),
        # delivery_mode=2 mensagem persistente (sobrevive a restart do broker)
        properties  = pika.BasicProperties(delivery_mode=2),
    )
    conn.close()
    print(f"[Gateway] Evento publicado: '{routing_key}'")


# ── SSE: filtro e histórico ──────────────────────────────────────────────────

def notificar_interessados(notif: dict):
    """Envia a notificação via SSE para os clientes que seguem a categoria.
    Notificações de promoção/hot deal também entram no histórico."""
    with lock:
        if notif["tipo"] != "ranking":
            historico.append(notif)
            if len(historico) > 50:
                historico.pop(0)

        enviados = 0
        for cid in interesses:
            if notif["categoria"] in interesses[cid] and cid in clientes:
                clientes[cid].put(notif)
                enviados += 1

    print(f"[Gateway] SSE '{notif['tipo']}' para {enviados} cliente(s)")


def enviar_historico(client_id: str, categorias: set):
    """Reenvia ao cliente as notificações passadas das categorias informadas
    (marcadas com historico=True para a interface diferenciar)."""
    with lock:
        if client_id not in clientes:
            return
        for notif in historico:
            if notif["categoria"] in categorias:
                copia = dict(notif)
                copia["historico"] = True
                clientes[client_id].put(copia)


# ── Consumidor em background ─────────────────────────────────────────────────

def consumidor():
    """Thread daemon que consome os eventos dos demais microsserviços.

    Valida a assinatura do produtor esperado antes de aceitar cada evento.
    """
    conn, ch = nova_conexao()

    ch.queue_declare(queue=FILA_GATEWAY, durable=True)
    for rk in ("promocao.publicada", "promocao.categoria", "promocao.destaque", "promocao.score"):
        ch.queue_bind(exchange=EXCHANGE, queue=FILA_GATEWAY, routing_key=rk)

    # prefetch_count=1: o worker só recebe 1 mensagem por vez (fair dispatch)
    ch.basic_qos(prefetch_count=1)

    def callback(ch, method, _props, body):
        """Processa um evento recebido, conforme a routing key."""
        rk = method.routing_key
        try:
            envelope = json.loads(body)

            if rk == "promocao.publicada": # Vem do MS.Promoção
                payload = validate_envelope(envelope, PROMOCAO_PUB_KEY)
                if payload is None:
                    print(f"[Gateway] Assinatura inválida em '{rk}'. Descartado.")
                else:
                    # remove o e-mail da loja antes de expor na lista pública
                    if "email" in payload:
                        del payload["email"]

                    payload["hot_deal"] = False
                    payload["score"]    = 0
                    
                    with lock:
                        promocoes[payload["id"]] = payload

                    print(f"[Gateway] Promoção na lista: {payload['titulo']}")

            elif rk == "promocao.categoria": # Vem do MS.Notificação
                payload = validate_envelope(envelope, NOTIFICACAO_PUB_KEY)
                if payload is None:
                    print(f"[Gateway] Assinatura inválida em '{rk}'. Descartado.")
                else:
                    payload["ts"] = int(time.time() * 1000)
                    notificar_interessados(payload)

            elif rk == "promocao.destaque": # Vem do MS.Ranking
                payload = validate_envelope(envelope, RANKING_PUB_KEY)
                if payload is None:
                    print(f"[Gateway] Assinatura inválida em '{rk}'. Descartado.")
                else:
                    # Tradução para o formato do SSE
                    notif = {
                        "tipo":        "hot_deal",
                        "promocao_id": payload["promocao_id"],
                        "titulo":      payload["titulo"],
                        "categoria":   payload["categoria"],
                        "score":       payload["score"],
                        "ts":          int(time.time() * 1000),
                    }
                    notificar_interessados(notif)

            elif rk == "promocao.score": # Vem do MS.Ranking a cada voto
                payload = validate_envelope(envelope, RANKING_PUB_KEY)
                if payload is None:
                    print(f"[Gateway] Assinatura inválida em '{rk}'. Descartado.")
                else:
                    pid = payload["promocao_id"]
                    with lock:
                        if pid in promocoes:
                            # Atualiza score
                            promocoes[pid]["score"]    = payload["score"]
                            promocoes[pid]["hot_deal"] = payload["hot_deal"]
                    notif = {
                        "tipo":        "ranking",
                        "promocao_id": pid,
                        "categoria":   payload["categoria"],
                        "score":       payload["score"],
                        "hot_deal":    payload["hot_deal"],
                    }
                    notificar_interessados(notif)

        except Exception as e:
            print(f"[Gateway] Erro ao processar mensagem: {e}")
        finally:
            # ACK sempre enviado para a mensagem não ficar requeued indefinidamente
            ch.basic_ack(delivery_tag=method.delivery_tag)

    ch.basic_consume(queue=FILA_GATEWAY, on_message_callback=callback)
    ch.start_consuming()


# ── Endpoints REST ───────────────────────────────────────────────────────────

@app.route("/api/promocoes", methods=["GET"])
def listar_promocoes():
    """Lista as promoções publicadas."""
    with lock:
        lista = list(promocoes.values())   # cópia para liberar o lock rapidamente
    return jsonify(lista)


@app.route("/api/promocoes", methods=["POST"])
def cadastrar_promocao():
    """Recebe uma promoção da loja e publica 'promocao.recebida' (assinado)."""
    dados = request.get_json(silent=True)
    if dados is None:
        return jsonify({"erro": "JSON inválido"}), 400

    titulo    = str(dados.get("titulo", "")).strip()
    categoria = str(dados.get("categoria", "")).strip().lower()
    if titulo == "" or categoria == "":
        return jsonify({"erro": "titulo e categoria são obrigatórios"}), 400

    payload = {
        "id":        str(uuid.uuid4()),   # ID único gerado localmente
        "titulo":    titulo,
        "descricao": str(dados.get("descricao", "")).strip(),
        "categoria": categoria,
        "preco":     str(dados.get("preco", "")).strip(),
        "email":     str(dados.get("email", "")).strip(),
    }
    publicar_evento("promocao.recebida", payload)
    return jsonify({"status": "recebida", "id": payload["id"]}), 202


@app.route("/api/promocoes/<promocao_id>/voto", methods=["POST"])
def votar(promocao_id: str):
    """Registra um voto e publica 'promocao.voto' (assinado)."""
    dados = request.get_json(silent=True)
    if dados is None:
        return jsonify({"erro": "JSON inválido"}), 400

    voto = str(dados.get("voto", "")).strip().lower()

    if voto not in ("positivo", "negativo"):
        return jsonify({"erro": "voto deve ser positivo ou negativo"}), 400

    with lock:
        promo = promocoes.get(promocao_id)

    if promo is None:
        return jsonify({"erro": "promoção não encontrada"}), 404

    publicar_evento("promocao.voto", {
        "promocao_id": promocao_id,
        "titulo":      promo["titulo"],
        "categoria":   promo["categoria"],
        "voto":        voto,
    })
    return jsonify({"status": "voto registrado"}), 202


@app.route("/api/interesses/<client_id>", methods=["GET"])
def listar_interesses(client_id: str):
    """Lista as categorias seguidas por um cliente."""
    with lock:
        lista = list(interesses.get(client_id, set()))
    return jsonify(lista)


@app.route("/api/interesses", methods=["POST"])
def registrar_interesse():
    """Registra interesse de um cliente em uma categoria."""
    dados = request.get_json(silent=True)
    if dados is None:
        return jsonify({"erro": "JSON inválido"}), 400

    client_id = str(dados.get("client_id", "")).strip()
    categoria = str(dados.get("categoria", "")).strip().lower()
    
    if client_id == "" or categoria == "":
        return jsonify({"erro": "client_id e categoria são obrigatórios"}), 400

    with lock:
        if client_id not in interesses:
            interesses[client_id] = set()
        interesses[client_id].add(categoria)

    # já entrega as notificações antigas dessa categoria
    enviar_historico(client_id, {categoria})
    return jsonify({"status": "ok"})


@app.route("/api/interesses", methods=["DELETE"])
def cancelar_interesse():
    """Cancela o interesse de um cliente em uma categoria."""
    dados = request.get_json(silent=True)
    if dados is None:
        return jsonify({"erro": "JSON inválido"}), 400

    client_id = str(dados.get("client_id", "")).strip()
    categoria = str(dados.get("categoria", "")).strip().lower()
    with lock:
        if client_id in interesses:
            interesses[client_id].discard(categoria)
    return jsonify({"status": "ok"})


@app.route("/api/stream/<client_id>", methods=["GET"])
def stream(client_id: str):
    """Mantém a conexão SSE com o cliente e envia as notificações da sua fila."""
    fila = queue.Queue()
    with lock:
        clientes[client_id] = fila
        if client_id not in interesses:
            interesses[client_id] = set()
        categorias_seguidas = set(interesses[client_id])   # snapshot para o histórico

    print(f"[Gateway] Cliente SSE conectado: {client_id}")
    # repõe o que já aconteceu nas categorias que o cliente segue
    enviar_historico(client_id, categorias_seguidas)

    def gerar():
        yield "data: " + json.dumps({"tipo": "conectado"}) + "\n\n"
        while True:
            try:
                notif = fila.get(timeout=15)
                yield "data: " + json.dumps(notif, ensure_ascii=False) + "\n\n"
            except queue.Empty:
                yield ": ping\n\n"   # keep-alive

    resposta = Response(gerar(), mimetype="text/event-stream")
    resposta.headers["Cache-Control"] = "no-cache"
    return resposta


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    """Inicia a thread consumidora e sobe o servidor Flask (REST + SSE)."""
    # Thread daemon: encerra automaticamente quando o processo principal sair
    t = threading.Thread(target=consumidor, daemon=True)
    t.start()
    time.sleep(1)

    print("=" * 50)
    print("     Sistema de Promoções — MS Gateway")
    print("     REST + SSE em http://localhost:5000")
    print("=" * 50)

    app.run(host="0.0.0.0", port=5000, threaded=True)


if __name__ == "__main__":
    main()
