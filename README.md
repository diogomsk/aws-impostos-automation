# 📦 Automatizador de Envio de Guias de Impostos

Este projeto automatiza o envio mensal de documentos fiscais (Pró-labore, INSS e Simples Nacional) para diferentes clientes, usando **AWS** e **Python**.  
O objetivo é facilitar a rotina de uma pequena empresa, reduzindo trabalho manual e garantindo que as guias sejam enviadas de forma correta e no prazo.

---

## Resumo do Projeto

-   **Upload de arquivos** via página web (HTML/JS), com envio direto para um bucket no S3.
-   **Processamento agendado** via AWS EventBridge → Lambda, que:
    -   Lê PDFs no S3
    -   Extrai informações relevantes (vencimentos, valores, faturamento)
    -   Envia e-mails personalizados com anexos usando SES
    -   Registra o histórico no DynamoDB para evitar reenvios e manter logs.
-   **Totalmente serverless**, rodando no **AWS Free Tier**.

---

## Arquitetura

![Arquitetura do Projeto](docs/arquitetura.png)

---

## Fluxo de Funcionamento

1. **Upload de PDFs**

    - O usuário acessa a página HTML hospedada no **CloudFront/S3**
    - O upload é feito via **API Gateway** para a Lambda `get-upload-url`
    - A Lambda gera uma URL pré-assinada e envia os arquivos para o bucket `upload-impostos`

2. **Processamento**

    - O **EventBridge** agenda execuções da Lambda `extrator-envio-impostos`
    - A Lambda busca arquivos no bucket `envio-impostos-atual`, extrai dados e envia e-mails pelo **SES**
    - Cada envio é registrado no **DynamoDB** para histórico e controle

3. **Armazenamento Histórico**
    - DynamoDB mantém registro de cada cliente, período e status do envio

---

## Passo a Passo para Rodar

### 1️⃣ Criar os Buckets no S3

-   `upload-impostos` — para receber uploads do site
-   `envio-impostos-atual` — onde ficam os PDFs prontos para envio
-   Habilitar CORS no bucket de upload:

```json
[
    {
        "AllowedHeaders": ["*"],
        "AllowedMethods": ["GET", "POST", "PUT", "HEAD", "OPTIONS"],
        "AllowedOrigins": ["*"],
        "ExposeHeaders": []
    }
]
```

### 2️⃣ Configurar SES

-   Acesse o **AWS SES**
-   Valide o domínio ou e-mail que será usado como **remetente**
-   Se sua conta SES estiver no **modo sandbox**:
    -   Valide também os e-mails **destinatários**
    -   Apenas endereços verificados poderão receber
-   Teste enviando um e-mail simples pelo console para garantir que a configuração está correta

---

### 3️⃣ Criar as Lambdas

-   **`get-upload-url`**

    -   Função responsável por gerar URLs pré-assinadas (pre-signed URLs) para que o front-end envie arquivos diretamente para o S3
    -   Deve ter permissões `s3:PutObject` para o bucket de upload

-   **`extrator-envio-impostos`**
    -   Função responsável por:
        -   Ler arquivos no bucket `envio-impostos-atual`
        -   Extrair informações de vencimento, valores e faturamento dos PDFs
        -   Montar e enviar e-mails personalizados com anexos via SES
        -   Registrar histórico no DynamoDB
    -   Deve ter permissões de:
        -   Leitura no S3 (`s3:GetObject`, `s3:ListBucket`)
        -   Envio no SES (`ses:SendRawEmail`)
        -   Escrita no DynamoDB (`dynamodb:PutItem`)

---

### 4️⃣ Configurar API Gateway

1. No **API Gateway**, crie uma nova API REST.
2. Crie um recurso `/upload-url`.
3. Adicione um método **POST** apontando para a Lambda `get-upload-url`.
4. Habilite **CORS** para permitir requisições do seu site hospedado no S3/CloudFront:
    - **Origin**: domínio do site (exemplo: `https://meusite.cloudfront.net`)
    - **Métodos permitidos**: `OPTIONS`, `POST`
    - **Headers permitidos**: `content-type`

---

### 5️⃣ Configurar EventBridge

1. Acesse o **Amazon EventBridge** e crie uma nova regra.
2. Nome sugerido: `lambda-envio-impostos-schedule`.
3. Escolha a frequência (ex.: todos os dias às 08:00).
4. Defina como destino a Lambda `extrator-envio-impostos`.
5. Salve e habilite a regra.

---

### 6️⃣ Criar Tabela no DynamoDB

1. No **DynamoDB**, crie uma tabela chamada `historico-envios`.
2. Configure:
    - **Chave primária**: `cliente` (String)
    - **Sort key**: `periodo` (String)
3. Essa tabela será usada para:
    - Garantir que não haja reenvio de guias para o mesmo cliente no mesmo período.
    - Guardar registros para histórico e auditoria.

---

## Stack Utilizada

-   **AWS Lambda** — processamento serverless
-   **AWS S3** — armazenamento de PDFs e hospedagem da página web
-   **AWS SES** — envio de e-mails
-   **AWS EventBridge** — agendamento de execução
-   **AWS DynamoDB** — armazenamento histórico
-   **AWS API Gateway** — endpoint para upload
-   **AWS CloudFront** — distribuição segura da página
-   **Python** — processamento de PDFs
-   **HTML/CSS/JavaScript** — página de upload
-   **PyPDF2** — leitura e extração de dados dos PDFs

---

## Melhorias Futuras

-   Painel web para visualizar status de envios (CloudFront + DynamoDB)
-   Autenticação na página de upload
-   Geração automática de logs detalhados no CloudWatch
-   Deploy automatizado com GitHub Actions
-   Infra como código usando Terraform ou AWS SAM

---

## Licença

Este projeto é open-source e pode ser adaptado livremente.
