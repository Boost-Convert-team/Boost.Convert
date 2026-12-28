# Boost.Convert

Conversor de arquivos online em português: **mais de 90 ferramentas** para documentos, PDF, imagens, vídeo e áudio, com plano Free e BoostConvert PRO pago por Pix ou cartão.

Em produção em [boostconvert.com.br](https://boostconvert.com.br), com usuários reais.

## Stack

- **Backend:** Python 3.12, Flask 3, Flask-SQLAlchemy, Flask-Migrate (Alembic), Flask-Login + login com Google (Authlib)
- **Banco:** PostgreSQL 16 em produção, SQLite em desenvolvimento e nos testes
- **Conversão:** LibreOffice (documentos Office), PyMuPDF, pdf2docx, Pillow + pillow-heif, pandas/openpyxl, FFmpeg (vídeo e áudio), Playwright (HTML → PDF)
- **Frontend:** templates Jinja, CSS próprio e JavaScript sem framework
- **Pagamento:** Mercado Pago Checkout Pro (Pix + cartão)
- **Deploy:** VPS Ubuntu, gunicorn atrás do nginx, systemd

## Estrutura

```
backend/
  app.py                    create_app(): config, extensões, segurança, blueprints
  config.py                 tudo vem de variáveis de ambiente
  models.py                 Usuario, DailyUsage, ConversionJob, BillingCheckout, BillingPayment...
  security.py               CSRF, rate limit, CSP, HTTPS canônico
  Blueprints/
    auth/                   cadastro, login e Google
    billing/                Mercado Pago: plans → settings → client → service → routes
    converter_routes/       uma rota por ferramenta, criada por fábrica a partir do registro
    services/
      access/               plano Free/PRO e limite de 24 horas
      convertions_services/ conversores por categoria + fila, validação e erros
      privacy/              retenção e apagamento dos arquivos
    main/                   páginas, SEO, guias, conta
  migrations/               Alembic
  tests/
frontend/
  templates/  static/
```

## Decisões

- **Fila no próprio app, conversão em processo separado.** Documentos rápidos, LibreOffice, OCR e vídeo têm pistas próprias, com rodízio entre pessoas, e cada conversão roda num processo filho com limite de tempo (as do LibreOffice já têm o processo dele). Por isso o gunicorn roda com **1 worker e várias threads**: com mais workers, cada um teria a sua fila e o status de um job sumiria no outro. O banco é a fonte da verdade: depois de um reinício (deploy, queda), as conversões interrompidas voltam sozinhas para a fila (até 2 tentativas). Só viram falha, com aviso para enviar de novo, as que dependiam de algo guardado só na memória, como a senha de um PDF, que nunca vai para o banco.
- **Arquivos apagados sozinhos.** Uploads e resultados saem do servidor depois de `CONVERSION_FILE_RETENTION_MINUTES`; só fica o registro de auditoria (LGPD).
- **Pagamento avulso, sem renovação automática.** Cada pagamento aprovado soma 1 mês ou 1 ano a `Usuario.pro_until`. O PRO dado à mão (`flask set-plan`) não tem prazo (`pro_until` vazio). O aviso do Mercado Pago (webhook) é só um sinal: o pagamento é lido de novo na API e precisa bater valor, moeda, ambiente e checkout do próprio usuário. Estorno retira só o período daquele pagamento. Pagamento repetido conta uma vez (`provider_payment_id` único + lock na linha do usuário).
- **Limite Free contado com lock.** A janela de 24 horas usa `pg_advisory_xact_lock` por usuário/sessão, para dois envios ao mesmo tempo não passarem do limite.

## Rodar localmente

```bash
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements.txt pytest   # Windows; no Linux, .venv/bin/
cd backend
AUTO_CREATE_DB=1 ../.venv/Scripts/python main.py                 # http://localhost:5001
```

Sem `DATABASE_URL`, o app usa SQLite em `backend/instance/`. O LibreOffice e o FFmpeg precisam estar instalados para as ferramentas de Office e de mídia.

## Testes

```bash
.venv/Scripts/python -m pytest backend/tests -q
```

`backend/scripts/qa_all_tools.py` converte um arquivo de exemplo em cada ferramenta (QA manual antes de deploy grande).

## Variáveis de ambiente

Veja `.env.production.example`. As principais:

| Variável | Para quê |
| --- | --- |
| `SECRET_KEY`, `DATABASE_URL` | obrigatórias em produção |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | login com Google |
| `GOOGLE_PICKER_API_KEY` | botão "Google Drive" nas áreas de envio (sem ela, fica escondido); `backend/scripts/configurar_google_drive.py` grava a chave |
| `GOOGLE_PICKER_APP_ID` | número do projeto no Google Cloud (padrão: o prefixo do `GOOGLE_CLIENT_ID`) |
| `MERCADOPAGO_ENABLED`, `MERCADOPAGO_ACCESS_TOKEN`, `MERCADOPAGO_SITE_URL`, `MERCADOPAGO_LIVE_MODE` | checkout do PRO |
| `MERCADOPAGO_MONTHLY_PRICE`, `MERCADOPAGO_ANNUAL_PRICE` | preços (padrão 25.90 e 199.90) |
| `CONVERSION_WORKERS` | conversões de documento, imagem e áudio ao mesmo tempo (padrão 3) |
| `CONVERSION_OCR_WORKERS`, `CONVERSION_VIDEO_WORKERS` | OCR e vídeos ao mesmo tempo (padrão 1 cada) |
| `CONVERSION_ISOLATION` | `0` converte dentro do servidor, sem processo separado |
| `CONVERSION_STALE_JOB_MINUTES` | depois de quanto tempo um job parado vira falha (padrão 60) |

## Deploy

Nada vai ao ar no push. Em **Actions → Deploy to Hostinger VPS → Run workflow**:

- **Publicar:** deixe a versão vazia. O que há de mais novo na `clean-main` vai ao ar e vira a próxima versão (`v2`, `v3`...), com a descrição que você escrever.
- **Voltar:** digite a versão (`v1`). As versões ficam em **Releases**, e a marcada como *Latest* é a que está no ar.

O deploy copia o banco (`/root/backups-boostconvert/deploy`, 5 últimas), instala as dependências, aplica as migrations, reinicia o serviço e confere se o site responde; se não responder, a versão anterior volta sozinha. Voltar versão não desfaz migrations. No fim, ele confere que uma sessão aberta antes do deploy continua valendo: as sessões dependem da `SECRET_KEY`, que nunca deve mudar.

Liberar o PRO à mão: `flask --app app:create_app set-plan email@exemplo.com pro`.

Dar a administração (página `/admin`): `flask --app app:create_app set-admin email@exemplo.com`. Para tirar, acrescente `--remover`.
