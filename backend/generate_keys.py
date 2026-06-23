"""
Gera pares de chaves RSA-2048 (privada + pública) para gateway, promocao,
ranking e notificacao.

Executar uma única vez antes de iniciar o sistema:
    python generate_keys.py

Saída: keys/<servico>_private.pem  keys/<servico>_public.pem
"""
import os
from Crypto.PublicKey import RSA

# Serviços que necessitam de par de chaves (todos os produtores de eventos assinados)
SERVICOS = ["gateway", "promocao", "ranking", "notificacao"]

# Diretório de saída para os arquivos PEM
KEYS_DIR = "keys"

os.makedirs(KEYS_DIR, exist_ok=True)

for servico in SERVICOS:
    # Gera chave RSA de 2048 bits (recomendação mínima atual de segurança)
    chave = RSA.generate(2048)

    priv_path = os.path.join(KEYS_DIR, f"{servico}_private.pem")
    pub_path  = os.path.join(KEYS_DIR, f"{servico}_public.pem")

    # Salva chave privada em formato PEM (PKCS#1)
    with open(priv_path, "wb") as f:
        f.write(chave.export_key())

    # Salva chave pública em formato PEM (PKCS#1)
    with open(pub_path, "wb") as f:
        f.write(chave.publickey().export_key())

    print(f"[OK] Chaves geradas para '{servico}': {priv_path}, {pub_path}")

print("\nChaves salvas em ./keys/")
