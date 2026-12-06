# diff2test

[English](README.md) | Türkçe

[![CI](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml/badge.svg)](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/diff-to-test.svg)](https://pypi.org/project/diff-to-test/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**diff2test**, `git diff` çıktısını analiz eden, mevcut testlerinizi few-shot örnekleme ile inceleyip projenizin test stilini öğrenen, değişen kod için birim/widget testleri üreten ve bunları kendi kendini düzelten (self-healing) doğrulama döngüsüyle test eden açık kaynaklı bir Python CLI ve Composite GitHub Action aracıdır.

![diff2test CLI akış önizlemesi (örnek)](docs/assets/cli-demo.gif)

*(Örnek CLI akış önizlemesi. `diff2test@v0` ile `quality-check: "true"` açıkken gerçek bir FastAPI PR'ında üretilen **canlı raporu** görmek için: [mehmetakifkucukkaya/diff2test-demo#1](https://github.com/mehmetakifkucukkaya/diff2test-demo/pull/1).)*

## Nasıl Çalışır?

1. **Diff & Filtreleme:** `git diff` üzerinden değişen kaynak dosyalarını çıkarır (lockfile, üretilmiş kod, doküman ve mevcut testleri hariç tutar) ve değişen sembolleri bulur.
2. **Few-Shot Stil Klonlama:** Depodaki en yakın mevcut testleri örnek olarak bağlama ekler; böylece üretilen testler projenizin import, fixture, mock ve isimlendirme alışkanlıklarına uyar.
3. **Self-Healing Doğrulama:** Üretilen testi işlemsel (transactional) olarak diske yazar, projenin test komutunu çalıştırır ve hata alırsa çıktıyı LLM'e geri besler (`max_retries` kadar). Bu sırada boş test (`assert True`, `skip`, azalan assertion) korumalarını uygular.
4. **Güvenli Teslimat:** Yerelde yalnızca geçen testleri bırakır; GitHub Actions'ta tek bir PR özet yorumunu günceller (`comment` modu) veya `[skip ci]` + `Generated-By: diff2test` ile commit atar (`commit` modu).

## Neden diff2test?

| Özellik | **diff2test** | Manuel Yazım | Genel AI Sohbet |
|---|---|---|---|
| Doğrudan PR / `git diff` odaklı | Evet | Manuel | Manuel kopyala-yapıştır |
| Projenin mevcut test stilini klonlar | Evet (few-shot) | Evet | Nadiren |
| Testi çalıştırıp hataları düzeltir | Evet (3 deneme) | Manuel | Hayır |
| Boş test & assertion azalması koruması | Evet | N/A | Hayır |
| Sıfır ek secret ile GitHub Actions | Evet (GitHub Models) | N/A | Harici kurulum gerekir |
| Mevcut test dosyalarının üzerine yazmaz | Evet | Manuel | Riskli |

## Hızlı Başlangıç

### GitHub Action (Ek Secret Olmadan)

Deponuza `.github/workflows/diff2test.yml` dosyasını ekleyin. Varsayılan **GitHub Models** sağlayıcısı ile (`models: read` izniyle) harici API anahtarı gerekmez:

```yaml
name: diff2test

on:
  pull_request:
    types: [opened, synchronize]

permissions:
  contents: write       # mode: commit kullanıldığında gerekir
  pull-requests: write  # PR özet yorumunu oluşturmak/güncellemek için gerekir
  models: read          # GITHUB_TOKEN ile GitHub Models çağrısı için gerekir

jobs:
  diff2test:
    runs-on: ubuntu-latest
    if: github.actor != 'github-actions[bot]'
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          # mode: commit için şunu da ekleyin: ref: ${{ github.head_ref }}

      - uses: mehmetakifkucukkaya/diff2test@v0
        with:
          mode: comment
```

### Yerel CLI

```bash
pip install diff-to-test
# Opsiyonel: LiteLLM ile Bedrock, Vertex AI, Cohere vb. için:
# pip install "diff-to-test[litellm]"

# Algılanan framework, profil ve uygun diff dosyalarını inceleyin
diff2test detect --base origin/main

# Mevcut daldaki değişiklikler için test üretin ve doğrulayın
export GITHUB_TOKEN="token"   # veya DIFF2TEST_API_KEY / sağlayıcıya özel env var
diff2test generate --base origin/main

# Açıklamalı .diff2test.yml şablonu oluşturun
diff2test init
```

## SSS ve Sınırlamalar

- **Gizlilik — LLM'e hangi kodlar gönderilir?**
  Yalnızca filtrelenmiş `git diff`, değişen kaynak dosya(lar) ve en fazla 2 benzer mevcut test dosyası seçtiğiniz sağlayıcıya gönderilir. %100 yerel ve ağsız kullanım için `provider: ollama` veya `provider: lmstudio` kullanabilirsiniz.
- **Maliyet:**
  Varsayılan `github` sağlayıcısı `GITHUB_TOKEN` üzerinden GitHub Models kullanır (GitHub Models kota/hız limitlerine tabidir). İstediğiniz zaman yerleşik sağlayıcılara (`openai`, `anthropic`, `gemini`, `deepseek`, `groq`, `openrouter`, `mistral`, `ollama`, `lmstudio`, `openai-compatible` veya `litellm`) geçebilirsiniz.
- **Desteklenen Diller ve Framework'ler:**
  `pytest` (`python-fastapi`), `flutter test` (`dart-flutter`), `go test` (`go-testing`), `vitest` (`typescript-vitest`), `jest` (`typescript-jest`), `cargo test` (`rust-cargo`), `phpunit` (`php-phpunit`), `pest` (`php-pest`) ve `mvn test` / `./gradlew test` (`java-junit5` ve `kotlin-junit5`) için yerleşik profiller sunulur. Genel `npm test` otomatik algılaması şu an deneyseldir (varsayılan olarak `generic` profili kullanılır). Yeni framework'ler [özel YAML profilleri](docs/writing-profiles.md) ile eklenebilir.
- **Bilinen Sınırlamalar ve Sorun Giderme:**
  - **Hız limitleri (`429`):** Varsayılan `fail-on-error: false` sayesinde kota aşımında PR kırılmaz, uyarı yorumu bırakılır. Gerekirse `.diff2test.yml` içinde `fallback_provider` / `fallback_model` tanımlayın, `model` değiştirin veya BYOK `api-key` kullanın.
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
