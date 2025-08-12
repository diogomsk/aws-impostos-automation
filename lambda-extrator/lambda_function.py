import os
import re
import unicodedata
import tempfile
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from email.mime.text import MIMEText

import boto3
from botocore.exceptions import ClientError
from PyPDF2 import PdfReader

# ===== Config via env =====
BUCKET_NAME = os.environ.get("BUCKET_NAME", "envio-impostos-atual")
DYNAMO_TABLE = os.environ.get("DYNAMO_TABLE", "Envios")
DESTINATARIO_TESTE = os.environ.get("DESTINATARIO_TESTE", "seu-email@exemplo.com")

# opcional: JSON simples em env, ex: {"DTMF":"email1@ex.com","Teste":"email2@ex.com"}
import json
CLIENTES_EMAILS = json.loads(os.environ.get("CLIENTES_EMAILS_JSON", "{}"))

# ===== AWS clients =====
s3 = boto3.client("s3")
ses = boto3.client("ses")
dynamodb = boto3.resource("dynamodb")
ENV_TABLE = dynamodb.Table(DYNAMO_TABLE)

dias_semana = {
    "Monday": "segunda-feira","Tuesday": "terça-feira","Wednesday": "quarta-feira",
    "Thursday": "quinta-feira","Friday": "sexta-feira","Saturday": "sábado","Sunday": "domingo",
}
meses = {
    "01": "Janeiro","02": "Fevereiro","03": "Março","04": "Abril","05": "Maio","06": "Junho",
    "07": "Julho","08": "Agosto","09": "Setembro","10": "Outubro","11": "Novembro","12": "Dezembro"
}
MESES_NUM = {
    "janeiro":"01","fevereiro":"02","março":"03","marco":"03","abril":"04","maio":"05","junho":"06",
    "julho":"07","agosto":"08","setembro":"09","outubro":"10","novembro":"11","dezembro":"12"
}

def normalize(text):
    return unicodedata.normalize("NFKD", text).encode("ASCII", "ignore").decode("utf-8").lower()

def s3_download_with_unicode_fallback(bucket, key, fileobj):
    try:
        s3.download_fileobj(bucket, key, fileobj)
        return key
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey"):
            alt_key = unicodedata.normalize("NFC", key)
            if alt_key != key:
                print(f"⚠️  Retry NFC para chave: {alt_key}")
                s3.download_fileobj(bucket, alt_key, fileobj)
                return alt_key
        raise

def extract_text_from_pdf(obj_key, label):
    print(f"⬇️  Baixando [{label}]: {obj_key}")
    with tempfile.NamedTemporaryFile() as tmp:
        final_key = s3_download_with_unicode_fallback(BUCKET_NAME, obj_key, tmp)
        tmp.seek(0)
        reader = PdfReader(tmp)
        text = ""
        for page in reader.pages:
            text += page.extract_text()
        return text

def extract_valor_vencimento(text):
    valor = re.search(r"Valor.*?(\d{1,3}(?:[\.,]\d{3})*[\.,]\d{2})", text)
    venc = re.search(r"(?:Vencimento|Pagar até).*?(\d{2}/\d{2}/\d{4})", text)
    return valor.group(1) if valor else "N/A", venc.group(1) if venc else "N/A"

def extract_prolabore_valor(text):
    m = re.search(r"R\$\s?(\d{1,3}(?:[\.,]\d{3})*[\.,]\d{2})", text)
    return m.group(1) if m else "N/A"

def extract_faturamento(text):
    fat_match = re.search(r"Base de cálculo:\s*R\$\s*([\d\.,]+)", text)
    aliq_match = re.search(r"Alíquota (efetiva|total):\s*([\d\.,]+%)", text)
    faturamento = fat_match.group(1) if fat_match else "0"
    aliquota = aliq_match.group(2) if aliq_match else "N/A"
    return faturamento, aliquota

def extract_periodo_from_filename(nome_arquivo):
    match = re.search(r"(\d{2})[.\-_/ ]?(\d{4})", nome_arquivo)
    if match:
        mes = meses.get(match.group(1), match.group(1))
        ano = match.group(2)
        return f"{mes}/{ano}"
    return "N/A"

def periodo_display_para_yyyymm(periodo_display: str) -> str:
    if not periodo_display or "/" not in periodo_display:
        return "0000-00"
    mes, ano = periodo_display.split("/", 1)
    mes = mes.strip(); ano = ano.strip()
    if mes.isdigit():
        mm = mes.zfill(2)
    else:
        mm = MESES_NUM.get(mes.lower(), "00")
    return f"{ano}-{mm}"

def log_envio_dynamodb(cliente, periodo_display, dados, chaves_s3, ses_message_id):
    periodo_key = periodo_display_para_yyyymm(periodo_display)
    item = {
        "cliente": cliente,
        "periodo": periodo_key,
        "status": "SENT",
        "createdAt": datetime.utcnow().isoformat() + "Z",
        "sesMessageId": ses_message_id,
        "arquivos": chaves_s3,
        "valores": {
            "prolabore": dados.get("valor_prolabore"),
            "inss_valor": dados.get("valor_inss"),
            "inss_venc": dados.get("venc_inss"),
            "sn_valor": dados.get("valor_simples"),
            "sn_venc": dados.get("venc_simples"),
            "faturamento": dados.get("faturamento"),
            "aliquota": dados.get("aliquota")
        }
    }
    try:
        ENV_TABLE.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(cliente) AND attribute_not_exists(periodo)"
        )
        print(f"🗂️ DynamoDB: registro criado para {cliente} {periodo_key}")
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            print(f"ℹ️ DynamoDB: registro já existia para {cliente} {periodo_key} (idempotente)")
        else:
            print(f"❌ Erro ao gravar no DynamoDB: {e}")

def montar_email(destinatario, cliente, periodo, dados):
    msg = MIMEMultipart()
    msg["Subject"] = f"{cliente} - Guias {periodo}"
    msg["From"] = DESTINATARIO_TESTE
    msg["To"] = destinatario

    data_inss = datetime.strptime(dados["venc_inss"], "%d/%m/%Y")
    dia_inss = dias_semana.get(data_inss.strftime("%A"), "N/A")

    data_simples = datetime.strptime(dados["venc_simples"], "%d/%m/%Y")
    dia_simples = dias_semana.get(data_simples.strftime("%A"), "N/A")

    body = f"""\
Olá! Seguem em anexo as guias referente {periodo}:

Recibos de pró-labore, para fins de fiscalização da receita federal;
Orientamos transferir os valores líquidos (R${dados['valor_prolabore']}) da conta da PJ para conta PF.

Guia de INSS (DARF) segue com vcto para {dados['venc_inss']}, {dia_inss} - R${dados['valor_inss']}

Guia do Simples Nacional, vcto para {dados['venc_simples']}, {dia_simples} - R${dados['valor_simples']}
Faturamento R${dados['faturamento']} - Alíquota total {dados['aliquota']}

Atenciosamente,
"""
    msg.attach(MIMEText(body, "plain"))

    for nome_arquivo, path in dados["anexos"].items():
        with tempfile.NamedTemporaryFile() as tmp:
            print(f"📎 Anexando: {path}")
            s3_download_with_unicode_fallback(BUCKET_NAME, path, tmp)
            tmp.seek(0)
            part = MIMEApplication(tmp.read(), _subtype="pdf")
            part.add_header("Content-Disposition", "attachment", filename=nome_arquivo)
            msg.attach(part)
    return msg

def ja_enviado(cliente, periodo_display):
    key = {"cliente": cliente, "periodo": periodo_display_para_yyyymm(periodo_display)}
    resp = ENV_TABLE.get_item(Key=key)
    return "Item" in resp

def lambda_handler(event, context):
    prefixos = s3.list_objects_v2(Bucket=BUCKET_NAME, Delimiter="/").get("CommonPrefixes", [])
    for p in prefixos:
        prefix = p["Prefix"]
        cliente = prefix.strip("/")

        try:
            objs = s3.list_objects_v2(Bucket=BUCKET_NAME, Prefix=prefix).get("Contents", [])
            nomes = [o["Key"] for o in objs if o["Key"].lower().endswith(".pdf")]

            print(f"📁 Arquivos encontrados na pasta {prefix}:")
            for nome in nomes:
                print(f"  - {nome}")

            recibo = next((n for n in nomes if "recibo" in normalize(n)), None)
            inss = next((n for n in nomes if "guiapagamento" in normalize(n)), None)
            simples = next((n for n in nomes if "sn" in normalize(n) and "declaracao" not in normalize(n)), None)
            declaracao = next((n for n in nomes if "declaracao" in normalize(n)), None)

            faltando = []
            if not recibo: faltando.append("Recibo")
            if not inss: faltando.append("Guia INSS")
            if not simples: faltando.append("Guia Simples")
            if not declaracao: faltando.append("Declaração SN")
            if faltando:
                print(f"⏳ Pasta {prefix} incompleta. Faltando: {', '.join(faltando)}")
                continue

            text_recibo = extract_text_from_pdf(recibo, "RECIBO")
            text_inss = extract_text_from_pdf(inss, "INSS")
            text_simples = extract_text_from_pdf(simples, "SIMPLES")
            text_declaracao = extract_text_from_pdf(declaracao, "DECLARACAO")

            valor_prolabore = extract_prolabore_valor(text_recibo)
            valor_inss, venc_inss = extract_valor_vencimento(text_inss)
            valor_simples, venc_simples = extract_valor_vencimento(text_simples)
            faturamento, aliquota = extract_faturamento(text_declaracao)
            periodo = extract_periodo_from_filename(declaracao)

            if ja_enviado(cliente, periodo):
                print(f"⏭️ Já existe envio para {cliente} {periodo}. Pulando.")
                continue

            destinatario = CLIENTES_EMAILS.get(cliente, DESTINATARIO_TESTE)

            dados = {
                "valor_prolabore": valor_prolabore,
                "valor_inss": valor_inss,
                "venc_inss": venc_inss,
                "valor_simples": valor_simples,
                "venc_simples": venc_simples,
                "faturamento": faturamento,
                "aliquota": aliquota,
                "anexos": {
                    "RECIBO_FOLHA.pdf": recibo,
                    "Guia INSS.pdf": inss,
                    "Guia Simples.pdf": simples,
                    "Declaração SN.pdf": declaracao,
                }
            }

            msg = montar_email(destinatario, cliente, periodo, dados)
            response = ses.send_raw_email(Source=msg["From"], Destinations=[msg["To"]], RawMessage={"Data": msg.as_string()})
            print(f"✅ E-mail enviado para {cliente}")

            chaves = [recibo, inss, simples, declaracao]
            log_envio_dynamodb(cliente, periodo, dados, chaves, response.get("MessageId"))

        except Exception as e:
            print(f"❌ Erro na pasta {prefix}: {str(e)}")
