# The Compliance Clerk — Intelligent Document Extraction System

A production-ready Python pipeline that reads Indian government land documents (NA Final Orders + Lease Deeds), extracts structured data using LLMs, and generates a clean Excel/CSV compliance report.

---

## 🚀 Project Overview

| Capability     | Detail                                                   |
| -------------- | -------------------------------------------------------- |
| Document types | NA Final Orders (text PDFs) + Lease Deeds (scanned PDFs) |
| Languages      | English + Gujarati                                       |
| LLM            | Groq (`llama-3.1-8b-instant`) (recommended)              |
| Output         | Excel + CSV structured report                            |
| Audit          | SQLite + JSONL logging                                   |

---

## 📁 Project Structure

```id="projstruct"
compliance_clerk/
│
├── files/                      # Input PDFs
│   ├── 251-p2 FINAL ORDER.pdf
│   ├── 255 FINAL ORDER.pdf
│   ├── 256 FINAL ORDER.pdf
│   ├── 257 FINAL ORDER.pdf
│   ├── Rampura Mota S.No.-251p2 Lease Deed No.-141.pdf
│   ├── Rampura Mota S.No.-255 Lease Deed No.-838.pdf
│   ├── Rampura Mota S.No.-256 Lease Deed No.-854.pdf
│   └── Rampura Mota S.No.-257 Lease Deed No.-837.pdf
│
├── output/                     # Generated outputs
│   ├── compliance_report.xlsx
│   ├── compliance_report.csv
│   ├── audit_log.jsonl
│   └── pipeline.log
│
├── .venv/                     # Virtual environment (ignored)
├── __pycache__/               # Python cache (ignored)
│
├── main.py                    # Entry point
├── extractor.py               # LLM extraction logic
├── ocr.py                     # PDF text + OCR extraction
├── exporter.py                # Excel + CSV writer
├── schema.py                  # Pydantic schemas
├── audit.py                   # Logging (SQLite + JSONL)
├── config.py                  # LLM configuration
│
├── compliance_audit.db        # SQLite DB
├── requirements.txt
├── README.md
├── .env.example
└── .env                       # API keys (not committed)
```

---

## ⚙️ Setup (Copy–Paste Ready)

### 1. Open project

```bash
cd compliance_clerk
```

---

### 2. Create virtual environment

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS/Linux
source .venv/bin/activate
```

---

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

---

### 4. Install Tesseract OCR

Download:
https://github.com/UB-Mannheim/tesseract/wiki

During install:

* ✔ Add to PATH
* ✔ Select languages:

  * eng (English)
  * guj (Gujarati)

Verify:

```bash
tesseract --version
tesseract --list-langs
```

---

### 5. Setup environment variables

```bash
copy .env.example .env   # Windows
cp .env.example .env     # macOS/Linux
```

Edit `.env`:

```bash
GROQ_API_KEY=your_key_here
```

---

### 6. Configure model

Open `config.py`:

```python
LLM_PROVIDER = "groq"
GROQ_MODEL = "llama-3.1-8b-instant"
```

---

## ▶️ Run the Project

```bash
python main.py
```

---

## 📊 Output

Generated inside:

```bash
output/
```

Files:

* `compliance_report.xlsx`
* `compliance_report.csv`
* `audit_log.jsonl`
* `pipeline.log`

---

## 📋 Output Columns

| Column              | Description           |
| ------------------- | --------------------- |
| Sr.no.              | Row number            |
| Village             | Village name          |
| Survey No.          | Survey number         |
| Area in NA Order    | Area                  |
| Dated               | Order date            |
| NA Order No.        | Order ID              |
| Lease Deed Doc. No. | Lease document number |
| Lease Area          | Lease area            |
| Lease Start         | Lease start date      |

---

## ⚠️ Limitations

* OCR noise may affect extraction accuracy
* Free-tier APIs may cause rate limiting
* LLM output may occasionally miss fields

---

## 🏆 Key Features

* OCR fallback for scanned PDFs
* Gujarati + English support
* Schema validation using Pydantic
* Retry + error handling
* Survey number normalization (Gujarati → English digits)
* Full audit logging

---

## 🚀 Quick Run (TL;DR)

```bash
pip install -r requirements.txt
copy .env.example .env
# add GROQ_API_KEY
python main.py
```

---

## 🎯 Result

Transforms unstructured government PDFs into a structured compliance-ready Excel report.

