---
name: tbr-pandadoc-consent-soa
description: >-
  Fast workflow to validate required inputs, generate pixel-aligned ACA Consent Form or Medicare
  Scope of Appointment (SOA MED-136) PDFs, upload to PandaDoc, send silently, and return the
  client signing link. Use whenever the user asks to create, fill, fix, or send a Consent Form
  or Medicare SOA on PandaDoc.
---

# TBR PandaDoc Consent & Medicare SOA Workflow

Create and activate PandaDoc signing links quickly while preserving the exact blank PDF branding/agent details and preventing overlapping signature boxes.

## Step 0 — Mandatory Input Gate (NEVER Skip)

Before creating any PDF or PandaDoc document, verify ALL required fields below are present. If anything is missing, **stop immediately and remind the user** in 1 concise Vietnamese sentence listing only the missing fields:

- **ACA Consent Form (`consent`):**
  1. **Tên khách hàng** (`Name`)
  2. **Số điện thoại** (`Phone`)
  3. **Email** (`Email` — required for PandaDoc Consent signing recipient)
  4. **Mẫu Consent / Agent NPN** (an uploaded blank PDF OR a bundled preset: `hoa_dao` = Hoa Dao `#20664479`, `aqp_khanh_nguyen` = Tu Quoc Khanh Nguyen `#20057695` + Anh Pham `#20011862`)

- **Medicare Scope of Appointment (`soa` — MED-136):**
  1. **Tên khách hàng** (`Name`)
  2. **Số điện thoại** (`Phone` — phone-only recipient `+1XXXXXXXXXX` is supported on PandaDoc!)
  3. **Địa chỉ đầy đủ** (`Address`)
  4. **Tên Plan + Loại Plan** (`PPO`, `HMO`, `PDP`, `Dental/Vision`, or `Medigap` — if `Plan` omits the type, ask/confirm before checking the box!)
  *(Defaults if user omits Agent details: `Phuc Trinh`, `281-872-6116`, `Inbound Call`, today's date `MM-DD-YYYY`.)*

## Step 1 — Generate Filled AcroForm PDF

Run [generate_form.py](./scripts/generate_form.py) with the workspace Python binary (`C:\Users\PC\AppData\Roaming\uv\tools\graphifyy\Scripts\python.exe`), outputting into `<Artifact Directory>/scratch/` (never leave temporary PDFs in `E:\Job`).

**Consent example:**
```powershell
C:\Users\PC\AppData\Roaming\uv\tools\graphifyy\Scripts\python.exe "E:\Job\.agents\skills\tbr-pandadoc-consent-soa\scripts\generate_form.py" consent --name "Client Name" --phone "(305) 988-0758" --email "client@example.com" --preset hoa_dao --out "<scratch>\Consent.pdf"
```
*(Pass `--blank-pdf "<uploaded_path>"` when the user uploads a custom blank Consent PDF.)*

**SOA example:**
```powershell
C:\Users\PC\AppData\Roaming\uv\tools\graphifyy\Scripts\python.exe "E:\Job\.agents\skills\tbr-pandadoc-consent-soa\scripts\generate_form.py" soa --name "Client Name" --phone "(734) 353-7205" --address "4837 Shellbark Dr, Ypsilanti, MI, 48197" --plan "Devoted Choice Giveback 002 MI (PPO)" --plan-line2 "H5177-002-000 (Giveback $152/mo)" --out "<scratch>\SOA.pdf"
```

Call `read_file` on the generated PDF to confirm zero text overlap and clean alignment on Page 1 & Page 2.

## Step 2 — Upload & Create PandaDoc Document

1. Request upload URL via `pandadoc_pandadoc / files_request_upload_url`:
   - Pass `file_name` (`.pdf`), exact byte size `content_length`, `content_type: "application/pdf"`.
2. HTTP `PUT` the raw bytes via Node `fetch` with exact matching `Content-Type: application/pdf` and `Content-Length` headers (`200 OK`).
3. Create document via `pandadoc_pandadoc / documents_create` with `source: "file"`, `parse_form_fields: true`:
   - **Consent:** `recipients: [{"email": ..., "first_name": ..., "last_name": ..., "phone": "+1...", "role": "Client"}]` and `fields` mapping the 2 signature widgets: `Signature1`, `Signature2` (`{"role": "Client", "value": ""}`). *(Today's date `MM/DD/YYYY` is automatically printed onto the `Date:` lines of Page 1 & Page 2 by `generate_form.py` so clients cannot forget or mistype the date.)*
   - **SOA:** `recipients: [{"first_name": ..., "last_name": ..., "phone": "+1...", "role": "Client"}]` and `fields` mapping `Signature1`, `SignatureDate` (`{"role": "Client", "value": ""}`).
4. Poll `documents_status_get` until `Draft`, then verify all fields show `"recipient_type": "signer"` via `documents_details_get`.

## Step 3 — Activate Signing Link Silently

1. Call `documents_send(document_id=..., silent=true)` so the live signing link (`recipients[0].shared_link`) activates immediately without sending unsolicited emails/SMS.
2. Return both `shared_link` (for the client) and `https://app.pandadoc.com/a/#/documents/<document_id>` (management link) in Vietnamese.

## Step 4 — Replacement / Fix Rule

Whenever fixing or re-issuing a Consent/SOA link for a client whose previous link already exists:
- **ALWAYS call `pandadoc_pandadoc / documents_archive(document_id=<old_id>)`** so the old link returns `HTTP 403` and can no longer be signed.
- Bundled templates live in [resources/](./resources/).
