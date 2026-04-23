# SPX / SPXW 0DTE Public Dashboard

Dashboard online com atualização automática para estudo do ambiente 0DTE de SPX/SPXW.

## O que ele faz
- consulta a página pública de delayed quotes da Cboe para SPX
- tenta extrair spot, call ATM, put ATM e hedges vizinhos
- recalcula regime, semáforo, plano sugerido e janela de entrada
- expõe tudo em `/api/snapshot`
- renderiza o painel em `/`

## Limite importante
Com fonte pública, o dashboard atualiza automaticamente, mas o feed pode vir **atrasado** ou mudar de layout sem aviso. Ele serve para estudo, paper-trading e monitoramento educacional.

## Rodar localmente
```bash
pip install -r requirements.txt
python app.py
```
Depois abra `http://127.0.0.1:8000`.

## Publicar no Render
1. Suba esta pasta para um repositório Git.
2. No Render, crie um novo Web Service a partir do repositório.
3. O `render.yaml` já define build e start.
4. Quando o deploy terminar, a URL pública já abrirá o dashboard.

## Endpoints
- `/` → dashboard
- `/api/snapshot` → JSON do painel
- `/api/health` → status simples

## Observações
- Sem execução de ordens.
- Se a fonte pública falhar, o sistema cai para `sample_data.json` para não quebrar a interface.
