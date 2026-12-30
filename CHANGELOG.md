# Changelog

## [0.10.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.9.1...v0.10.0) (2026-12-30)


### Features

* **config:** add monorepo workspaces support for polyglot repositories ([#98](https://github.com/mehmetakifkucukkaya/diff2test/issues/98)) ([913ce0e](https://github.com/mehmetakifkucukkaya/diff2test/commit/913ce0ed186d6e4a21931338dc8f997a95107752))
* **context:** add 1-hop local dependency signature summaries ([#92](https://github.com/mehmetakifkucukkaya/diff2test/issues/92)) ([7713568](https://github.com/mehmetakifkucukkaya/diff2test/commit/77135687dd03d6a089e51f1f437e458f9009bc5f))
* **llm:** add HTTP connection pooling, token usage tracking, and Anthropic prompt caching ([#96](https://github.com/mehmetakifkucukkaya/diff2test/issues/96)) ([32f2596](https://github.com/mehmetakifkucukkaya/diff2test/commit/32f25965eb626d47039edc82f509e2036f37fdab))
* **pipeline:** add --concurrency option for safe parallel file test generation ([#97](https://github.com/mehmetakifkucukkaya/diff2test/issues/97)) ([d653fea](https://github.com/mehmetakifkucukkaya/diff2test/commit/d653fea5f9451190e71ee0a73e58378b1dfebe60))
* **quality:** add targeted line mutation testing for TypeScript, JavaScript, and Go ([#94](https://github.com/mehmetakifkucukkaya/diff2test/issues/94)) ([f783e85](https://github.com/mehmetakifkucukkaya/diff2test/commit/f783e85f9c024bd1230cfa97ccd7b80f89762930))
* **runner:** add structural guards and suspected-bug detection for TS, JS, Dart, and Go ([#93](https://github.com/mehmetakifkucukkaya/diff2test/issues/93)) ([329f901](https://github.com/mehmetakifkucukkaya/diff2test/commit/329f90154e3ef1700246dad84c88c23f6add3ad3))


### Performance Improvements

* **quality:** use git worktree for isolated mutation testing with copytree fallback ([#95](https://github.com/mehmetakifkucukkaya/diff2test/issues/95)) ([4cecfc8](https://github.com/mehmetakifkucukkaya/diff2test/commit/4cecfc8665d1bf8b7184dbc12ad6fdfd12491f62))

## [0.9.1](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.9.0...v0.9.1) (2026-12-24)


### Bug Fixes

* **runner:** bind managed tests to source/body hashes, report SKIPPED, and scope suspected bugs ([#90](https://github.com/mehmetakifkucukkaya/diff2test/issues/90)) ([c4c0244](https://github.com/mehmetakifkucukkaya/diff2test/commit/c4c0244d1964dac69a06de5df00b34e0e4288a23))

## [0.9.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.8.0...v0.9.0) (2026-12-23)


### Features

* managed test updates with source hash cache and README support matrix ([#88](https://github.com/mehmetakifkucukkaya/diff2test/issues/88)) ([b50a9fe](https://github.com/mehmetakifkucukkaya/diff2test/commit/b50a9fea3a0e8ee02e1456d5e3485f8fbd66addf))
* **runner:** detect and report suspected source bugs during self-healing ([#89](https://github.com/mehmetakifkucukkaya/diff2test/issues/89)) ([833b3bc](https://github.com/mehmetakifkucukkaya/diff2test/commit/833b3bc9ae6272b140707b2d5e35569027543541))


### Bug Fixes

* **security:** isolate test and coverage subprocesses from secrets ([#86](https://github.com/mehmetakifkucukkaya/diff2test/issues/86)) ([a33cfd5](https://github.com/mehmetakifkucukkaya/diff2test/commit/a33cfd5bc882394c78df1ca0de21647d512aa93a))

## [0.8.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.7.4...v0.8.0) (2026-12-13)


### Features

* Dart LCOV accuracy, mutant guards, modern symbol extraction, and --working-tree ([#85](https://github.com/mehmetakifkucukkaya/diff2test/issues/85)) ([f050168](https://github.com/mehmetakifkucukkaya/diff2test/commit/f050168360bdf1294ab6a9d6305f667e29fed443))


### Bug Fixes

* polyglot filtering, mutation copytree ignores, Flutter excludes, and provider default ([#83](https://github.com/mehmetakifkucukkaya/diff2test/issues/83)) ([b6bd2ce](https://github.com/mehmetakifkucukkaya/diff2test/commit/b6bd2ce1a79dac89b079ebf717c1cf930fa51fbd))

## [0.7.4](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.7.3...v0.7.4) (2026-12-08)


### Documentation

* upgrade README for launch and fix v0 major tag in publish workflow ([#80](https://github.com/mehmetakifkucukkaya/diff2test/issues/80)) ([8efc545](https://github.com/mehmetakifkucukkaya/diff2test/commit/8efc545db47607bd6848221b7b91bd31e1633dda))

## [0.7.3](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.7.2...v0.7.3) (2026-12-08)


### Bug Fixes

* **ci:** support DEEPSEEK_API_KEY and skip gracefully in Live E2E ([#79](https://github.com/mehmetakifkucukkaya/diff2test/issues/79)) ([564c08f](https://github.com/mehmetakifkucukkaya/diff2test/commit/564c08f21aab045ea1e38f9c18b7caa1f1332661))
* **llm:** fail fast when the retired github provider is selected ([#75](https://github.com/mehmetakifkucukkaya/diff2test/issues/75)) ([91d79ab](https://github.com/mehmetakifkucukkaya/diff2test/commit/91d79ab6970ea7cc0452d54686c470cccc1da08f))

## [0.7.2](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.7.1...v0.7.2) (2026-12-06)


### Bug Fixes

* **ci:** publish to pypi when release-please completes ([#70](https://github.com/mehmetakifkucukkaya/diff2test/issues/70)) ([f8911dd](https://github.com/mehmetakifkucukkaya/diff2test/commit/f8911dd27f0e140a376d814270325bd26a0919c4))

## [0.7.1](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.7.0...v0.7.1) (2026-12-06)


### Bug Fixes

* **ci:** read the loop-guard actor from the event payload ([#69](https://github.com/mehmetakifkucukkaya/diff2test/issues/69)) ([f3e672f](https://github.com/mehmetakifkucukkaya/diff2test/commit/f3e672f443bf917058e8a43f20d201a6ca2f225d))
* extract guarded symbols, paginate comments, report empty runs, and accept kotest specs ([#68](https://github.com/mehmetakifkucukkaya/diff2test/issues/68)) ([da23d32](https://github.com/mehmetakifkucukkaya/diff2test/commit/da23d32d28c876fd4df148fd7234e4ba67453967))
* harden mutation baseline, command parsing, loop guard, and rust targets ([#66](https://github.com/mehmetakifkucukkaya/diff2test/issues/66)) ([c035225](https://github.com/mehmetakifkucukkaya/diff2test/commit/c0352258c88f53650d06922d075d7de00750c7de))

## [0.7.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.6.0...v0.7.0) (2026-12-06)


### Features

* **lang:** add Java and Kotlin (JUnit 5 - Maven / Gradle) support ([#65](https://github.com/mehmetakifkucukkaya/diff2test/issues/65)) ([2a0a2a9](https://github.com/mehmetakifkucukkaya/diff2test/commit/2a0a2a93a93a7531e296241b4a256786c76c6400))


### Bug Fixes

* **flutter:** count verify() assertions, include Dart test helpers, and ignore empty LCOV ([#63](https://github.com/mehmetakifkucukkaya/diff2test/issues/63)) ([73e27c7](https://github.com/mehmetakifkucukkaya/diff2test/commit/73e27c798c98f857a058ac7c83dbac764b60bdfa))

## [0.6.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.5.0...v0.6.0) (2026-12-03)


### Features

* **quality:** add quality thresholds, surviving-mutant feedback, and PR gate warnings ([#62](https://github.com/mehmetakifkucukkaya/diff2test/issues/62)) ([8a7fa37](https://github.com/mehmetakifkucukkaya/diff2test/commit/8a7fa37cffba1b4f090fad7974f03f601da7f0fb))


### Bug Fixes

* **quality:** use target Python interpreter for coverage and add Go/TS coverage ([#61](https://github.com/mehmetakifkucukkaya/diff2test/issues/61)) ([66d1439](https://github.com/mehmetakifkucukkaya/diff2test/commit/66d1439d878ea5cc043547e9a9218e7d95b1ccf6))


### Documentation

* link live quality-checked demo PR and add DI service benchmark ([#59](https://github.com/mehmetakifkucukkaya/diff2test/issues/59)) ([a75dd24](https://github.com/mehmetakifkucukkaya/diff2test/commit/a75dd2435e8709fe66c68a2308055d995efd9d9e))

## [0.5.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.4.0...v0.5.0) (2026-12-03)


### Features

* **lang:** add PHP (PHPUnit / Pest) support ([#56](https://github.com/mehmetakifkucukkaya/diff2test/issues/56)) ([db86d99](https://github.com/mehmetakifkucukkaya/diff2test/commit/db86d99ff1062bbe74f63a2cc13403fd5a417561)), closes [#38](https://github.com/mehmetakifkucukkaya/diff2test/issues/38)
* **quality:** add opt-in --quality-check reporting for CLI and PR comments ([#57](https://github.com/mehmetakifkucukkaya/diff2test/issues/57)) ([6044e38](https://github.com/mehmetakifkucukkaya/diff2test/commit/6044e38fde894b1992716d56f5f0cb7ad690f48c))


### Bug Fixes

* **flutter:** inject pubspec package import URI into Dart test context ([#55](https://github.com/mehmetakifkucukkaya/diff2test/issues/55)) ([befcdfa](https://github.com/mehmetakifkucukkaya/diff2test/commit/befcdfa7a0aafc24451c33abd669124531556ee2))


### Documentation

* **benchmarks:** record live Python and Flutter results on deepseek-chat ([#54](https://github.com/mehmetakifkucukkaya/diff2test/issues/54)) ([a3a9e5a](https://github.com/mehmetakifkucukkaya/diff2test/commit/a3a9e5ad1955a73819395e74bc8d2484ac266cf2))
* **php:** document phpunit/pest profiles and exclude vendor/** ([#58](https://github.com/mehmetakifkucukkaya/diff2test/issues/58)) ([da5103b](https://github.com/mehmetakifkucukkaya/diff2test/commit/da5103b4a3552ad9ac3a6d2b3e7bea6fa9a351b0))
* sync rust-cargo built-in profile and v0.4.0 configuration docs ([#52](https://github.com/mehmetakifkucukkaya/diff2test/issues/52)) ([7364c0a](https://github.com/mehmetakifkucukkaya/diff2test/commit/7364c0ae8e1dd89cb1aac7e442fef08d4bdfa90c))

## [0.4.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.3.0...v0.4.0) (2026-12-03)


### Features

* **profiles:** add rust-cargo profile ([#46](https://github.com/mehmetakifkucukkaya/diff2test/issues/46)) ([0b199ac](https://github.com/mehmetakifkucukkaya/diff2test/commit/0b199ac551498e7d3f72d1c369cacf9e08457445)), closes [#26](https://github.com/mehmetakifkucukkaya/diff2test/issues/26)
* **quality:** add changed-line coverage, mutation testing, and Python/Flutter benchmark harness ([#51](https://github.com/mehmetakifkucukkaya/diff2test/issues/51)) ([f9cc6c1](https://github.com/mehmetakifkucukkaya/diff2test/commit/f9cc6c1fdd2c5fbde3468a2264f26acf433f4940))
* **symbols:** add optional tree-sitter symbol extraction with regex fallback ([#47](https://github.com/mehmetakifkucukkaya/diff2test/issues/47)) ([63a958e](https://github.com/mehmetakifkucukkaya/diff2test/commit/63a958ef190bfe6863de95a8d8b8b76e5a06f48d))


### Bug Fixes

* **context:** apply profile test_dir, test_file_pattern, and example_globs ([#50](https://github.com/mehmetakifkucukkaya/diff2test/issues/50)) ([52a8665](https://github.com/mehmetakifkucukkaya/diff2test/commit/52a8665320571250ca34f181ebdf06975ea4b638))
* **git:** preserve deletion-only diff hunks in filter, symbols, and prompts ([#49](https://github.com/mehmetakifkucukkaya/diff2test/issues/49)) ([81b92c1](https://github.com/mehmetakifkucukkaya/diff2test/commit/81b92c1a340f4986f683b556ec7322a38b00e965))
* **runner:** harden hollow-test, assertion-weakening, and changed-symbol guards ([#48](https://github.com/mehmetakifkucukkaya/diff2test/issues/48)) ([bd73c6e](https://github.com/mehmetakifkucukkaya/diff2test/commit/bd73c6eeb94a99ba0b43a6e2dfa23f00893201d7))


### Documentation

* sync README provider list and fallback_model with v0.3.0 ([#44](https://github.com/mehmetakifkucukkaya/diff2test/issues/44)) ([b2b7c5e](https://github.com/mehmetakifkucukkaya/diff2test/commit/b2b7c5e7403ff435e69bc878ee50d207a449394b))

## [0.3.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.2.0...v0.3.0) (2026-12-02)


### Features

* **llm:** add fallback_provider and fallback_model on rate limits ([#43](https://github.com/mehmetakifkucukkaya/diff2test/issues/43)) ([9076172](https://github.com/mehmetakifkucukkaya/diff2test/commit/90761723cec9f3d2601eb915a9ce75240c0f13d4))
* **llm:** add native anthropic client and openrouter, mistral, lmstudio presets ([#41](https://github.com/mehmetakifkucukkaya/diff2test/issues/41)) ([e4c9f02](https://github.com/mehmetakifkucukkaya/diff2test/commit/e4c9f02b48bd0ea8f02e6bcc262135cb48c4b1ae))

## [0.2.0](https://github.com/mehmetakifkucukkaya/diff2test/compare/v0.1.1...v0.2.0) (2026-12-02)


### Features

* **config:** auto-detect Vitest and Jest from package.json ([#34](https://github.com/mehmetakifkucukkaya/diff2test/issues/34)) ([dc9a7a4](https://github.com/mehmetakifkucukkaya/diff2test/commit/dc9a7a4f2bfd8251b7357e9fd9ba100f8c37462c))
* **profiles:** add built-in typescript-vitest and typescript-jest profiles ([#35](https://github.com/mehmetakifkucukkaya/diff2test/issues/35)) ([0cf9163](https://github.com/mehmetakifkucukkaya/diff2test/commit/0cf9163b9626eb5fe70cf1fcf096fd45efc53a6d))
* **profiles:** add Go testing profile ([#29](https://github.com/mehmetakifkucukkaya/diff2test/issues/29)) ([6a12800](https://github.com/mehmetakifkucukkaya/diff2test/commit/6a1280065fe16dc1d9f321ada97cc8e2f8aceffe))


### Bug Fixes

* **ci:** configure packages root in release-please-config.json ([#36](https://github.com/mehmetakifkucukkaya/diff2test/issues/36)) ([96a453b](https://github.com/mehmetakifkucukkaya/diff2test/commit/96a453b7eeb68c70a9c7700fb93893289a910a40))
* **ci:** fix Action Self-Test on push to main ([#33](https://github.com/mehmetakifkucukkaya/diff2test/issues/33)) ([bcf71f8](https://github.com/mehmetakifkucukkaya/diff2test/commit/bcf71f850d84fc64b9620b88151ae6e8f2d490ac))
* **git:** support non-ascii and quoted paths in git diff ([2cfca96](https://github.com/mehmetakifkucukkaya/diff2test/commit/2cfca966959421514c21923c6ca79cc8dc51fb7d))
* **llm:** use deepseek-chat as default deepseek model ([bf50d97](https://github.com/mehmetakifkucukkaya/diff2test/commit/bf50d97ece868ea3b5236b0a4f3e6d713cf80bbb))


### Documentation

* align profile schema, dart-flutter name, and provider list ([c6ad6b7](https://github.com/mehmetakifkucukkaya/diff2test/commit/c6ad6b73187e96fdd03781f48ee82375aa9e5a0d))
* clarify illustrative gif, demo repo link, and experimental frameworks ([a7f4dda](https://github.com/mehmetakifkucukkaya/diff2test/commit/a7f4ddadfb9c6b6f4a86d1f9cca5f7e405d9d5d0))
