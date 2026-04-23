# SPX 0DTE Lens — Deploy Guide

Dashboard educacional de opções 0DTE (SPX/SPXW) com dados públicos atrasados da CBOE.

---

## Opção A — Render.com (recomendado, gratuito)

### Pré-requisitos
- Conta no [GitHub](https://github.com) (gratuita)
- Conta no [Render.com](https://render.com) (gratuita, conecta com GitHub)

### Passo a passo

**1. Criar repositório no GitHub**
```bash
# Na sua máquina, dentro da pasta spx_deploy:
git init
git add .
git commit -m "SPX 0DTE Lens — initial deploy"

# Crie um repositório no GitHub (github.com → New repository)
# Depois:
git remote add origin https://github.com/SEU_USUARIO/spx-0dte-lens.git
git branch -M main
git push -u origin main
```

**2. Criar Web Service no Render**
1. Acesse [dashboard.render.com](https://dashboard.render.com)
2. Clique em **"New +"** → **"Web Service"**
3. Conecte sua conta GitHub se ainda não fez
4. Selecione o repositório `spx-0dte-lens`
5. Render detecta o `render.yaml` automaticamente — clique **"Apply"**
6. Aguarde o deploy (1-2 minutos)
7. URL pública gerada: `https://spx-0dte-lens.onrender.com`

> **Nota:** No plano gratuito do Render, o serviço "hiberna" após 15min sem acesso
> e leva ~30s para acordar na próxima visita. Para manter sempre ativo, use
> um serviço de ping como [UptimeRobot](https://uptimerobot.com) (gratuito).

---

## Opção B — Railway.app (alternativa, $5 crédito grátis/mês)

```bash
# Instalar Railway CLI
npm install -g @railway/cli

# Login
railway login

# Deploy (dentro da pasta spx_deploy)
railway init
railway up
```

URL gerada automaticamente. Sem hibernação.

---

## Opção C — Rodar localmente

```bash
# Instalar dependências
pip install -r requirements.txt

# Iniciar servidor
python app.py

# Abrir no browser
# http://localhost:8000
```

---

## Opção D — Docker (qualquer VPS/servidor)

```bash
# Build
docker build -t spx-0dte-lens .

# Rodar
docker run -p 8000:8000 spx-0dte-lens

# Abrir: http://localhost:8000
```

Para rodar num servidor remoto (DigitalOcean, AWS, etc.):
```bash
# No servidor:
docker run -d --restart always -p 80:8000 spx-0dte-lens
```

---

## Variáveis de ambiente

| Variável | Padrão | Descrição |
|---|---|---|
| `PORT` | `8000` | Porta do servidor HTTP |
| `CACHE_TTL_SEC` | `12` | Segundos entre re-fetches da CBOE |
| `HOST` | `0.0.0.0` | Endereço de bind |

---

## Endpoints da API

| Endpoint | Descrição |
|---|---|
| `/` | Dashboard completo |
| `/api/snapshot` | JSON com todos os dados |
| `/api/health` | Status do serviço |

---

## Notas importantes

- Feed CBOE é **atrasado ~15 minutos** (dados públicos gratuitos)
- Se a CBOE mudar o layout da página, o sistema cai para `sample_data.json` automaticamente
- Ferramenta educacional — **sem execução de ordens**
