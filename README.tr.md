# diff2test

[English](README.md) | Türkçe

[![CI](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml/badge.svg)](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/diff-to-test.svg)](https://pypi.org/project/diff-to-test/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**diff2test**, `git diff` çıktısını analiz eden, mevcut testlerinizi few-shot örnekleme ile inceleyip projenizin test stilini öğrenen, değişen kod için birim/widget testleri üreten ve bunları kendi kendini düzelten (self-healing) doğrulama döngüsüyle — ayrıca opsiyonel `--quality-check` (değişen satır kapsamı, AST mutation testing ve yaşayan mutantları öldürme döngüsü) ile — doğrulayan açık kaynaklı bir Python CLI ve Composite GitHub Action aracıdır.

![diff2test CLI akış önizlemesi (örnek)](docs/assets/cli-demo.gif)

*(Örnek CLI akış önizlemesi. Canlı PR yorumu örneği aşağıdadır.)*

### Canlı PR Raporu Örneği

`diff2test@v0` ve `quality-check: "true"` ile gerçek bir FastAPI PR'ında ([mehmetakifkucukkaya/diff2test-demo#1](https://github.com/mehmetakifkucukkaya/diff2test-demo/pull/1)) otomatik üretilen rapor:

| Kaynak | Test | Durum | Deneme | Değişen Satır Kapsamı | Mutation Skoru |
|---|---|---|---|---|---|
| `app/main.py` | `tests/app/test_main.py` | PASS | 3 | 100.0% | 100.0% (1/1) |
| `app/discounts.py` | `tests/app/test_discounts.py` | PASS | 1 | 100.0% | 100.0% (5/5) |

## Nasıl Çalışır?

1. **Diff & Filtreleme:** `git diff` üzerinden değişen kaynak dosyalarını çıkarır (lockfile, üretilmiş kod, doküman ve mevcut testleri hariç tutar) ve değişen sembolleri bulur.
2. **Few-Shot Stil Klonlama:** Depodaki en yakın mevcut testleri örnek olarak bağlama ekler; böylece üretilen testler projenizin import, fixture, mock ve isimlendirme alışkanlıklarına uyar.
3. **Self-Healing Doğrulama:** Üretilen testi işlemsel (transactional) olarak diske yazar, projenin test komutunu çalıştırır ve hata alırsa çıktıyı LLM'e geri besler (`max_retries` kadar). Bu sırada boş test (`assert True`, `skip`, azalan assertion) korumalarını uygular.
4. **Kalite Kontrolü (`--quality-check` / `quality-check: "true"`):** Değişen satır kapsamını ölçer ve hedefli mutation testing çalıştırır (desteklenen dillerde); geçen bir testin öldüremediği mutant kalırsa assertion'ları güçlendirmek için LLM'i tekrar tetikler.
5. **Güvenli Teslimat:** Yerelde yalnızca geçen testleri bırakır, kendi ürettiği `diff2test:managed` dosyalarını yerinde günceller (insan yazımı testlere dokunmaz); GitHub Actions'ta tek bir PR özet yorumunu günceller (`comment` modu) veya `[skip ci]` + `Generated-By: diff2test` ile commit atar (`commit` modu).

## Dil ve Özellik Desteği

| Dil / Framework | Otomatik Algılama & Test Üretimi | Değişen Satır Kapsamı | Mutation Testing |
|---|---|---|---|
| **Python** (`pytest`) | Evet (`python-fastapi`) | Evet (`sys.settrace`) | Evet (AST mutator) |
| **Dart / Flutter** (`flutter test`) | Evet (`dart-flutter`) | Evet (`lcov.info`) | Evet (satır mutator) |
| **TypeScript / JS** (`vitest`, `jest`) | Evet (`typescript-vitest`, `typescript-jest`) | Evet (`lcov.info`) | Evet (satır mutator) |
| **Go** (`go test`) | Evet (`go-testing`) | Evet (`coverprofile`) | Evet (satır mutator) |
| **Rust** (`cargo test`) | Evet (`rust-cargo`) | — | — |
| **PHP** (`phpunit`, `pest`) | Evet (`php-phpunit`, `php-pest`) | — | — |
| **Java / Kotlin** (`maven`, `gradle`) | Evet (`java-junit5`, `kotlin-junit5`) | — | — |

## Neden diff2test?

| Özellik | **diff2test** | Kodlama Ajanları (Copilot / Cursor / Claude Code) | Genel AI Sohbet |
|---|---|---|---|
| Her PR'da CI'da otomatik çalışır | Evet (manuel komut gerekmez) | İsteğe bağlı / görev tetikli | Manuel kopyala-yapıştır |
| `git diff` odaklı + repo test stilini klonlar | Evet (few-shot) | Repo bağlamını okuyabilir | Nadiren |
| Testi çalıştırıp hataları düzeltir | Evet (3 deneme) | Evet (ajan döngüsü) | Hayır |
| Yerleşik boş test & assertion azalması koruması | Evet (`check_guards`) | Yerleşik kapı yok | Hayır |
| Opsiyonel değişen satır kapsamı + mutation kapıları | Evet (`--quality-check`) | Yerleşik kapı yok | Hayır |
| BYOK veya %100 yerel (`ollama` / `lmstudio`), satıcı kilidi yok | Evet | Genelde satıcı/plana bağlı | Sohbet arayüzüne bağlı |
| İnsan yazımı testlerin üzerine asla yazmaz | Evet (yönetilen imza) | Mevcut dosyaları değiştirebilir | Riskli |

## Hızlı Başlangıç

### GitHub Action (BYOK Kurulumu)

Deponuza `.github/workflows/diff2test.yml` dosyasını ekleyin. **GitHub Models 2026-07-30'da emekliye ayrıldı**, bu yüzden bir BYOK sağlayıcının API anahtarı gerekir — `api-key` ile geçin (veya sağlayıcıya özel env değişkenini kullanın):

```yaml
name: diff2test

on:
  pull_request:
    types: [opened, synchronize]

permissions:
  contents: write       # mode: commit kullanıldığında gerekir
  pull-requests: write  # PR özet yorumunu oluşturmak/güncellemek için gerekir

jobs:
  diff2test:
    runs-on: ubuntu-latest
    if: github.actor != 'github-actions[bot]'
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          persist-credentials: false # mode: comment için önerilir; mode: commit'te kaldırın
          # mode: commit için şunu da ekleyin: ref: ${{ github.head_ref }}

      - uses: mehmetakifkucukkaya/diff2test@v0
        with:
          mode: comment
          provider: openai
          api-key: ${{ secrets.OPENAI_API_KEY }}
          quality-check: "true" # Opsiyonel: değişen satır kapsamı + mutation kontrolü
```

### Yerel CLI

```bash
pip install diff-to-test
# Opsiyonel: LiteLLM ile Bedrock, Vertex AI, Cohere vb. için:
# pip install "diff-to-test[litellm]"

# Algılanan framework, profil ve uygun diff dosyalarını inceleyin
diff2test detect --base origin/main

# Mevcut daldaki değişiklikler için test üretin, doğrulayın ve kalite kontrolünden geçirin
export OPENAI_API_KEY="sk-..."   # veya DIFF2TEST_API_KEY / başka sağlayıcının env var'ı
diff2test generate --base origin/main --provider openai --quality-check

# Veya Ollama ile %100 yerel ve ücretsiz çalıştırın (API anahtarı veya ağ çağrısı yok)
diff2test generate --base origin/main --provider ollama --quality-check

# Açıklamalı .diff2test.yml şablonu oluşturun
diff2test init
```

## SSS ve Sınırlamalar

- **Gizlilik ve Güvenlik — LLM'e hangi kodlar gönderilir ve test süreçleri yalıtılır mı?**
  Yalnızca filtrelenmiş `git diff`, değişen kaynak dosya(lar) ve en fazla 2 benzer mevcut test dosyası seçtiğiniz sağlayıcıya gönderilir. %100 yerel ve ağsız kullanım için `provider: ollama` veya `provider: lmstudio` kullanabilirsiniz.
  Test ve coverage alt süreçleri izin listesine (allowlist) dayalı temiz bir ortamla çalışır (API anahtarları ve `GITHUB_TOKEN` geçirmez; testleriniz özel değişken gerektiriyorsa `.diff2test.yml` içinde `test_env_passthrough` ile açabilirsiniz). Ortam temizliği tam bir işletim sistemi sandbox'ı değildir — güvenilmeyen dış PR'lar için testleri ağsız bir konteynerde veya secret'sız ayrı bir CI işinde çalıştırın.
- **Maliyet:**
  Anahtarı siz getirirsiniz: bir sağlayıcı seçin (`openai`, `anthropic`, `gemini`, `deepseek`, `groq`, `openrouter`, `mistral`, `ollama`, `lmstudio`, `openai-compatible` veya `litellm`) ve anahtarını `api-key` / `DIFF2TEST_API_KEY` / sağlayıcının kendi env değişkeniyle verin. Eski sıfır-secret `github` sağlayıcısı (GitHub Models) 2026-07-30'da GitHub tarafından emekliye ayrıldı ve artık BYOK sağlayıcı seçmenizi söyleyen açık bir hatayla durur.
- **Desteklenen Diller ve Framework'ler:**
  `pytest` (`python-fastapi`), `flutter test` (`dart-flutter`), `go test` (`go-testing`), `vitest` (`typescript-vitest`), `jest` (`typescript-jest`), `cargo test` (`rust-cargo`), `phpunit` (`php-phpunit`), `pest` (`php-pest`) ve `mvn test` / `./gradlew test` (`java-junit5` ve `kotlin-junit5`) için yerleşik profiller sunulur. Genel `npm test` otomatik algılaması şu an deneyseldir (varsayılan olarak `generic` profili kullanılır). Yeni framework'ler [özel YAML profilleri](docs/writing-profiles.md) ile eklenebilir.
- **Bilinen Sınırlamalar ve Sorun Giderme:**
  - **Hız limitleri (`429`):** Varsayılan `fail-on-error: false` sayesinde kota aşımında PR kırılmaz, uyarı yorumu bırakılır. Gerekirse `.diff2test.yml` içinde `fallback_provider` / `fallback_model` tanımlayın, `model` değiştirin veya başka bir sağlayıcının `api-key` değerini kullanın.
  - **Fork PR'ları:** Fork'tan açılan PR'larda yazma izni olmadığı için `mode: commit` otomatik olarak `mode: comment` moduna düşer.
  - **Shallow clone:** `fetch-depth: 0` önerilir; `fetch-depth: 1` kullanılırsa `diff2test` taban dalını otomatik fetch eder.
  - **Üretilen assertion'ları gözden geçirin:** Self-healing döngüsü testlerin mevcut koda karşı geçtiğini doğrular, ancak kaynak kodun iş mantığına uygun olduğunu garanti etmez. Hatalı bir davranışın geçen test olarak kalıcılaşmaması için PR'lardaki beklenen değerleri mutlaka inceleyin (varsayılan mod zaten `mode: comment`'tir).
  - **En uygun kullanım alanı / Kapsam:** İş mantığı, dependency injection ile mock'lanabilen servis katmanları ve odaklı birim/widget testlerinde en yüksek verimi verir (bkz. [Benchmark ve Kalite Ölçümü](docs/benchmarks.md)); ağır çoklu-servis veritabanı veya uçtan uca entegrasyon testlerinin yerini almaz.

## Dokümantasyon

- [Konfigürasyon Referansı](docs/configuration.md)
- [Özel Profil Yazma Rehberi](docs/writing-profiles.md)
- [Benchmark ve Kalite Ölçümü](docs/benchmarks.md)
- [Katkı Rehberi](CONTRIBUTING.md)
- [Güvenlik Politikası](SECURITY.md)

## Lisans

MIT — ayrıntılar için [LICENSE](LICENSE) dosyasına bakın.
