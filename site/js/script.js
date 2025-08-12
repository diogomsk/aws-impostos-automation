// ===== CONFIGURE AQUI =====
const API =
    "https://454b3fvrz5.execute-api.us-east-1.amazonaws.com/dev/upload-url"; // sua rota
const MAX_MB = 10;

// ===== Helpers =====
const $ = (sel) => document.querySelector(sel);
const list = $("#list");
const input = $("#file");
const drop = $("#drop");
const btn = $("#enviar");
const clienteEl = $("#cliente");

function renderList() {
    list.innerHTML = "";
    const files = Array.from(input.files || []);
    if (!files.length) {
        list.style.display = "none";
        return;
    }
    list.style.display = "grid";
    files.forEach((f) => {
        const item = document.createElement("div");
        item.className = "item";
        item.innerHTML = `
      <div class="name">${f.name}</div>
      <div class="status">Aguardando</div>
      <div class="bar"><span></span></div>
    `;
        item._file = f;
        list.appendChild(item);
    });
}
function setStatus(item, text, cls) {
    const el = item.querySelector(".status");
    el.textContent = text;
    el.className = "status " + (cls || "");
}
function setProgress(item, pct) {
    item.querySelector(".bar > span").style.width = `${pct}%`;
}

function validar(cliente, files) {
    if (!cliente || !/^[A-Za-z0-9_-]{1,50}$/.test(cliente)) {
        alert("Informe o cliente (letras, números, _ e -).");
        return false;
    }
    if (!files.length) {
        alert("Selecione ao menos 1 PDF.");
        return false;
    }
    for (const f of files) {
        if (!f.name.toLowerCase().endsWith(".pdf")) {
            alert(`Apenas PDF: ${f.name}`);
            return false;
        }
        if (f.size > MAX_MB * 1024 * 1024) {
            alert(`Arquivo > ${MAX_MB}MB: ${f.name}`);
            return false;
        }
    }
    return true;
}

async function getPresigned(cliente, filename) {
    const res = await fetch(API, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cliente, filename }),
    });
    if (!res.ok) {
        throw new Error(`API ${res.status}: ${await res.text()}`);
    }
    return res.json();
}
async function uploadToS3(presigned, file, onProgress) {
    const form = new FormData();
    Object.entries(presigned.fields).forEach(([k, v]) => form.append(k, v));
    form.append("Content-Type", "application/pdf");
    form.append("file", file);

    // Usar XHR para progresso do upload
    const xhr = new XMLHttpRequest();
    const p = new Promise((resolve, reject) => {
        xhr.upload.onprogress = (e) => {
            if (e.lengthComputable && onProgress)
                onProgress(Math.round((e.loaded / e.total) * 100));
        };
        xhr.onload = () =>
            xhr.status >= 200 && xhr.status < 300
                ? resolve()
                : reject(new Error(`S3 ${xhr.status}: ${xhr.responseText}`));
        xhr.onerror = () => reject(new Error("Falha de rede no upload S3"));
    });
    xhr.open("POST", presigned.uploadUrl, true);
    xhr.send(form);
    return p;
}

// ===== UI events =====
drop.addEventListener("click", () => input.click());
drop.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        input.click();
    }
});
drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("drag");
});
drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("drag");
    if (!e.dataTransfer.files?.length) return;
    input.files = e.dataTransfer.files;
    renderList();
});
input.addEventListener("change", renderList);

btn.addEventListener("click", async () => {
    const cliente = clienteEl.value.trim();
    const files = Array.from(input.files || []);
    if (!validar(cliente, files)) return;

    btn.disabled = true;
    btn.textContent = "Enviando...";
    try {
        // sequencial para evitar 429/CORS em massa
        for (const item of list.querySelectorAll(".item")) {
            const file = item._file;
            setStatus(item, "Gerando URL…");
            setProgress(item, 5);

            let presigned;
            try {
                presigned = await getPresigned(cliente, file.name);
            } catch (e) {
                setStatus(item, e.message, "err");
                setProgress(item, 0);
                continue;
            }

            setStatus(item, "Enviando…");
            try {
                await uploadToS3(presigned, file, (pct) =>
                    setProgress(item, Math.max(10, pct))
                );
                setStatus(item, "OK", "ok");
                setProgress(item, 100);
            } catch (e) {
                setStatus(item, e.message, "err");
                setProgress(item, 0);
            }
        }
    } finally {
        btn.disabled = false;
        btn.textContent = "Enviar arquivos";
    }
});
