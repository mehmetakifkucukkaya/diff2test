# diff2test

[English](README.md) | Türkçe

[![CI](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml/badge.svg)](https://github.com/mehmetakifkucukkaya/diff2test/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/diff-to-test.svg)](https://pypi.org/project/diff-to-test/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**diff2test**, `git diff` çıktısını analiz eden, mevcut testlerinizi few-shot örnekleme ile inceleyip projenizin test stilini öğrenen, değişen kod için birim/widget testleri üreten ve bunları kendi kendini düzelten (self-healing) doğrulama döngüsüyle test eden açık kaynaklı bir Python CLI ve Composite GitHub Action aracıdır.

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

## Dokümantasyon

- [Konfigürasyon Referansı](docs/configuration.md)
- [Özel Profil Yazma Rehberi](docs/writing-profiles.md)
- [Katkı Rehberi](CONTRIBUTING.md)
- [Güvenlik Politikası](SECURITY.md)

## Lisans

MIT — ayrıntılar için [LICENSE](LICENSE) dosyasına bakın.
