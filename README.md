# Frontend-Agent-Workflow

Tim agen AI yang mengerjakan tiket di proyek **frontend web**, dari cek tiket sampai siap direview:

```mermaid
flowchart LR
  A[Tiket Todo] -->|/validate-tiket| B[In Progress]
  B -->|/develop-tiket| C[Ready To Review]
  C -->|kamu / QA| D[Done]
  D -->|/rilis-tiket| E[Masuk branch integrasi]
  E -->|/branch-manager| F[Rilis + tag + production]
```

Kamu cukup mengetik satu perintah. Agen membaca tiket, menulis kode beserta tesnya, menguji di browser dan membandingkannya dengan **prototipe dari workflow UI/UX**, membuat halaman pratinjau, membuka PR, lalu menulis komentar di tiket. Keputusan penting (deploy ke production, merge, tiket ke Done) **tetap di tanganmu**.

Semua aturan kerjanya ditulis sebagai **spec** (Markdown): 15 peran di `agents/`, 5 alur dan 34 skill di `skills/`. Spec yang sama bisa dijalankan dengan dua cara:

| Cara | Untuk siapa | Butuh |
| --- | --- | --- |
| **A. Runtime mandiri** (`agent`, baru di agentic-1.0) | Menjalankan workflow tanpa agen coding apa pun; cocok untuk otomasi | Python 3.11+, API key model |
| **B. Di dalam agen coding** | Kamu sudah memakai Claude Code, Codex, Gemini CLI, Copilot, Cursor, atau OpenCode | Agen coding itu + `adapters/harness/install.sh` |

> **Ketergantungan:** model bisa diganti, harness milik sendiri. Runtime menjangkau model hanya lewat satu port (`ModelPort`); mengganti provider cukup dengan satu adapter dan satu baris config. Loop agen, izin, gate, dan penyimpanan ditulis di repo ini, tanpa framework agen dan tanpa Claude Code.

---

## A. Runtime mandiri (mulai cepat)

```bash
git clone https://github.com/roiskhoiron/Frontend-Agent-Workflow.git
cd Frontend-Agent-Workflow
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,anthropic]"
agent validate-config            # cek spec + config/runtime.yaml
```

Coba alur lengkap tanpa API key, dengan **model palsu ber-skrip** (contoh di `examples/`):

```bash
P=~/kode/toko-web                                   # project yang dikerjakan
agent --workspace $P ticket add WEB-1 "Login gagal di Safari"
agent --workspace $P --model-script examples/validate-tiket.part1.json run validate-tiket WEB-1
agent --workspace $P status                         # ada GATE yang menunggu keputusanmu
agent --workspace $P approve <gate-id> --by namamu
agent --workspace $P --model-script examples/validate-tiket.part2.json resume validate-tiket.WEB-1
agent --workspace $P logs WEB-1.validate-tiket.s8.r9   # log JSON per langkah + biaya
```

Dengan model sungguhan: `export ANTHROPIC_API_KEY=...` (hanya lewat environment, tidak pernah di file), lalu jalankan `agent --workspace $P run validate-tiket WEB-1` tanpa `--model-script`.

**Aman secara default:**
- **Dry-run:** tidak ada yang ditulis sampai kamu menambah `--no-dry-run`.
- **Tolak kecuali diizinkan:** tiap role hanya boleh memakai tool dan folder yang tercantum di `config/runtime.yaml`.
- **Gate:** perubahan penting (mis. menggeser tiket) berhenti sampai kamu `approve` atau `reject`.
- **Data tidak tepercaya:** isi tiket dan output tool tidak pernah dianggap instruksi.

| Perintah | Gunanya |
| --- | --- |
| `agent validate-config` | Periksa semua spec dan config |
| `agent run <alur> <KODE...>` | Jalankan alur untuk satu atau beberapa tiket (epic) |
| `agent resume <epic\|run>` | Lanjutkan setelah gate diputuskan atau setelah proses mati |
| `agent approve` / `reject <gate>` | Keputusanmu di gate |
| `agent status` / `logs <run>` | Posisi epic, gate yang menunggu, log per langkah |
| `agent eval` | Uji perilaku tiap role dengan model palsu |

Penjelasan lengkap (arsitektur, model izin, alur gate, cara menambah role/tool/provider): **[docs/runtime.md](docs/runtime.md)**. Yang belum bisa dilakukan: **[docs/known-gaps.md](docs/known-gaps.md)**.

---

## B. Di dalam agen coding

```bash
pip install pillow
npm i -g playwright && npx playwright install chromium
./install.sh             # = adapters/harness/install.sh: pilih agen coding + global/project
bash tests/run.sh        # harus muncul: ALL PASS
```

Installer menanyakan **agen coding mana** (boleh lebih dari satu) dan **global** (semua project) atau **project** (satu folder). Bisa juga langsung: `./install.sh --agent codex --scope global`.

| Agen coding | Skill | Pagar keamanan otomatis |
| --- | --- | --- |
| Claude Code | ✓ | ✓ shell, edit file, tiket |
| OpenAI Codex, Gemini CLI, GitHub Copilot | ✓ | ✓ shell, edit file |
| Cursor | ✓ | ✓ shell saja |
| OpenCode, agen lain (`generic`) | ✓ | — (aturan saja) |

Siapkan project sekali:
1. Akun uji: `echo ".env.agent.local" >> .gitignore`, lalu salin `templates/env.agent.local` ke root project sebagai `.env.agent.local` dan isi.
2. Jalankan perintah pertama. Agen bertanya **"Tiket project ini dikelola di mana?"** (Jira, GitHub, GitLab, Linear, atau lainnya; bingung → agen menyarankan GitHub Projects atau GitLab Issue Board), lalu repo desain, branch, hosting, server API, dan ukuran layar. Jawabannya disimpan.

| Perintah | Kapan dipakai | Hasil |
| --- | --- | --- |
| `/validate-tiket KODE` | Tiket baru di Todo: layak dikerjakan? | Laporan + screenshot bertanda, komentar, tiket ke In Progress bila layak |
| `/develop-tiket KODE` | Tiket In Progress: kerjakan | Kode + tes, laporan uji, link pratinjau, PR, tiket ke Ready To Review |
| `/rilis-tiket KODE` | Ada feedback QA di tiket | Tiket kembali ke Todo, deploy ke staging, atau PR tiket di-merge (dengan izinmu) |
| `/branch-manager --rilis KODE` | Mau rilis satu versi | Dokumen rilis, PR rilis, tag `vX.Y.Z`, deploy production (dengan izinmu) |
| `/audit-issue "keluhan"` | Ada keluhan tapi belum jadi tiket | Laporan penelusuran + saran tiket, tanpa mengubah apa pun |

Flag: `--solo` / `--tim`, `--batch` / `--separate`, `--uat` (lengkapnya di [docs/alur-kerja.md](docs/alur-kerja.md)). Detail pemasangan: [docs/pasang.md](docs/pasang.md).

**Di kedua cara, agen pasti berhenti dan bertanya** sebelum deploy ke production, merge PR, memulai hotfix, atau bila akun uji tidak ada. Agen **tidak pernah** memindah tiket ke Done atau menutup issue.

---

## Istilah singkat

| Istilah | Artinya |
| --- | --- |
| **KODE** | Nomor tiket, mis. `WEB-123` (atau `#123` dari GitHub/GitLab, ditulis agen sebagai `WEB-123`) |
| **Skill flow / skill internal** | Lima perintah di atas / langkah-langkah kecil yang dijalankan perintah itu (mis. `/test-browser`) |
| **Epic** | Beberapa tiket yang dijalankan bersama dalam satu alur (`--batch`) |
| **Run** | Satu role mengerjakan satu langkah alur untuk satu tiket; semua kejadiannya tercatat di event log |
| **Gate** | Titik berhenti sampai manusia memutuskan (`approve` / `reject`) |
| **Handoff** | Hasil kerja satu role yang diserahkan ke role berikutnya |
| **Dry-run** | Mode simulasi: tidak ada yang ditulis atau diubah |
| **Prototipe** | Acuan desain dari workflow UI/UX; tiap state layar punya alamat sendiri. Kodenya tidak disalin; yang dipakai hanya **token** |
| **AC / TC** | Syarat selesai di tiket / langkah uji. Hasil: Lulus, Gagal, atau Tertahan |
| **Guard** | Pagar otomatis di agen coding (cara B); di runtime perannya diambil kebijakan izin per role |

Daftar lengkap istilah dan padanannya di kode: [docs/glossary.md](docs/glossary.md).

## Kalau ada masalah

| Muncul pesan | Lakukan |
| --- | --- |
| `config tidak valid: ...` | Pesannya menyebut berkas dan bagian yang salah; perbaiki lalu `agent validate-config` lagi |
| `environment variable ANTHROPIC_API_KEY is not set` | Set API key di environment, atau coba dulu dengan `--model-script` |
| Run berhenti `gate_pending` | Normal: `agent status`, lalu `agent approve <gate> --by namamu` dan `agent resume <epic>` |
| `DIBLOKIR oleh guard: ...` / `DITOLAK oleh kebijakan` | Pagar bekerja. Baca alasannya; ubah izin role di `config/runtime.yaml` hanya bila memang disengaja |
| `belum punya daftar status` (cara B) | Pilih kolom/status papan yang ditunjukkan agen untuk Todo, In Progress, Ready To Review |

Lainnya: [docs/masalah-umum.md](docs/masalah-umum.md).

## Panduan lengkap

| Halaman | Isi |
| --- | --- |
| [Runtime](docs/runtime.md) | Arsitektur DDD, cara menjalankan, model izin, alur gate, menambah role/tool/provider |
| [Known gaps](docs/known-gaps.md) | Yang belum dikerjakan agentic-1.0 dan alasannya |
| [Glosarium](docs/glossary.md) · [Peta konteks](docs/context-map.md) | Istilah spec ↔ nama di kode; hubungan antar bounded context |
| [Rencana migrasi](docs/agentic-migration-plan.md) | Audit spec, urutan pengerjaan, keputusan, progres |
| [Alur kerja + skill set](docs/alur-kerja.md) | Langkah tiap perintah, semua flag, masukan desain, 34 skill internal |
| [Tim agen](docs/tim-agen.md) | Peran, nama, dan model tiap agen |
| [Pagar keamanan](docs/pagar-keamanan.md) | Yang diblokir guard dan kapan agen bertanya |
| [Alat + MCP](docs/alat.md) | Skrip `bin/`, alat uji/deploy, pembersihan otomatis |
| [Pasang di agen coding](docs/pasang.md) | Pilihan agen + scope, apa yang dipasang per agen |
| [Masalah umum](docs/masalah-umum.md) | Gejala dan solusinya |
| [Rancangan dan keputusan](docs/design-summary.md) | Beda dengan Mobile, keputusan desain, pertanyaan terbuka |
| [CHANGELOG](CHANGELOG.md) | Riwayat rilis |

## Isi repo

| Folder | Isi |
| --- | --- |
| `agents/`, `skills/` | **Spec**: 15 peran, 5 skill flow, 34 skill internal, aturan bersama di `skills/_shared/` |
| `config/runtime.yaml` | Yang ditambahkan runtime ke spec: model, batas, izin per role, role per langkah alur |
| `src/agent/` | Runtime: `workflow`, `execution`, `governance`, `integration`, `interfaces/cli` |
| `evals/`, `examples/` | Skenario eval per role dan skrip model palsu untuk mencoba alur |
| `adapters/harness/` | Opsional, untuk cara B: installer, guard, adapter hook agen coding |
| `bin/`, `templates/` | Skrip pembantu (screenshot bertanda, tracing rilis, dll.) dan template akun uji |
| `tests/py/`, `tests/*.sh` | Tes runtime (pytest) dan tes kit harness (`bash tests/run.sh`) |
| `docs/` | Panduan lengkap |

**Untuk kontributor:** commit kecil dengan Conventional Commits. Sebelum commit: `ruff check src tests/py && mypy && lint-imports && pytest && agent eval && bash tests/run.sh`. Setiap perubahan perintah, skrip, atau aturan wajib memperbarui README atau `docs/` di commit yang sama (`tests/readme_test.sh` memeriksanya).
