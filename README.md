# Sistema de Promoções

Trabalho de Sistemas Distribuídos: gerenciamento e divulgação de promoções, usando microsserviços orientados a eventos.

Backend em Python (4 microsserviços, comunicação via RabbitMQ), frontend em Node.js (Express servindo HTML/CSS/JS). Eventos assinados digitalmente (RSA), notificações em tempo real via SSE, e-mail pela API da Resend.

## Arquitetura

Os microsserviços não se chamam diretamente. Toda comunicação entre eles passa pelo RabbitMQ (exchange `Promocoes`, tipo topic).

### Eventos

| Evento             | Publica         | Consome                     |
|---------------------|-----------------|----------------------------|
| promocao.recebida  | Gateway         | MS Promoção                 |
| promocao.publicada | MS Promoção     | Gateway, MS Notificação     |
| promocao.voto      | Gateway         | MS Ranking                  |
| promocao.score     | MS Ranking      | Gateway                     |
| promocao.destaque  | MS Ranking      | Gateway, MS Notificação     |
| promocao.categoria | MS Notificação  | Gateway                     |

Cada evento é assinado (RSA + PKCS1v1.5 + SHA-256) com a chave privada de quem publica e validado com a chave pública correspondente do outro lado. Eventos sem assinatura válida são descartados.

Hot deal é score (votos positivos menos negativos) maior ou igual a 3. O evento `promocao.score` sai a cada voto, então o score atualiza em tempo real e a promoção pode sair do destaque se o score cair de novo.

## Rodando o projeto

Precisa de Python 3.10+, Node.js 18+ e RabbitMQ rodando em localhost.

```bash
sudo systemctl start rabbitmq-server

pip install -r requirements.txt
python generate_keys.py        # só na primeira vez, gera keys/

# cada um num terminal:
python ms_promocao.py
python ms_ranking.py
python ms_notificacao.py
python gateway.py              # sobe REST + SSE em :5000
```

Frontend, em outro terminal, na pasta com o package.json:

```bash
npm install
npm start                      # Express em :3000
```

O server.js só serve os arquivos estáticos e expõe /config.js, que injeta a URL do Gateway no navegador (window.GATEWAY_URL). Nenhuma lógica de negócio passa por ele, é puramente estático mais configuração. Pra apontar pra um Gateway em outro endereço, exporte GATEWAY_URL antes do npm start.

Pra mandar e-mail de verdade, em vez de só simular no terminal, exporte RESEND_API_KEY antes de rodar o ms_notificacao.py. Sem domínio próprio verificado no Resend, só dá pra mandar para o e-mail da conta usada pra criar a API key. Qualquer outro destinatário não recebe.

## Endpoints

| Método | Rota                         | O que faz                 |
|--------|------------------------------|---------------------------|
| GET    | /api/promocoes               | lista promoções           |
| POST   | /api/promocoes               | cadastra (loja)           |
| POST   | /api/promocoes/<id>/voto     | vota                      |
| GET    | /api/interesses/<client_id>  | lista interesses seguidos |
| POST   | /api/interesses              | segue categoria           |
| DELETE | /api/interesses              | cancela categoria         |
| GET    | /api/stream/<client_id>      | conexão SSE               |

## Testando manualmente

1. Na aba Consumidor, siga uma categoria (por exemplo eletronico).
2. Na aba Loja, cadastre uma promoção nessa categoria. A notificação chega sozinha, sem recarregar a página.
3. Vote +1 três vezes na promoção. Ela vira hot deal e a loja recebe e-mail.
4. Vote -1. O score cai e ela sai do destaque.

## Limitações conhecidas

- Estado todo em memória, em dicts Python. Reiniciar qualquer serviço perde os dados acumulados.
- Quem assina os eventos de cadastro e voto é o Gateway, em nome de quem fez a requisição. Não é a loja assinando com chave própria.
- clientes e interesses no Gateway não removem entradas de quem desconectou, só acumulam.
