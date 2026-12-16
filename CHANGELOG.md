# Changelog

## [0.15.0](https://github.com/arisu-archive/arona-flatbuffers/compare/v0.14.0...v0.15.0) (2026-12-16)


### ⚠ BREAKING CHANGES

* **schema:** FlatData.StatType and MX.Data.Excel.StatType now use the 102 canonical FlatData.StatType members and IDs from Blue Archive Global 1.96.484093 (e.g. None=0, MaxHP=1, AttackPower=2, DefensePower=3, HealPower=4, CriticalDamageRate=12, MoveSpeed=13) instead of the 10 incorrect MX.MinigameShooting.StatType values previously emitted; the six minigame-only names (AttackRange, CriticalRate, EvasionRate, Hp, LifeStealRate, ShotTime) are removed without aliases. MX.Data.Excel.ConquestConditionType (5 canonical values instead of 9, removing 8 wrong names) and MX.Data.Excel.MultipleConditionCheckType (3 canonical values instead of 2) now match their canonical FlatData declarations, and all 223 shared enums are defined once under FlatData with forwarding aliases in Excel.

### Bug Fixes

* **schema:** regenerate Global 1.96.484093 enums with shared FlatData definitions ([8bec45c](https://github.com/arisu-archive/arona-flatbuffers/commit/8bec45cc53d275422e64014470c7b8c4c85f4758))

## [0.14.0](https://github.com/arisu-archive/arona-flatbuffers/compare/v0.13.0...v0.14.0) (2026-12-08)


### Features

* **apk:** generate schema for 1.96.484093 ([#93](https://github.com/arisu-archive/arona-flatbuffers/issues/93)) ([cefa79e](https://github.com/arisu-archive/arona-flatbuffers/commit/cefa79e3eedd851313c161ce8d4ca00f5a86d9fe))

## [0.13.0](https://github.com/arisu-archive/arona-flatbuffers/compare/v0.12.0...v0.13.0) (2026-11-10)


### Features

* **apk:** generate schema for 1.96.474931 ([#91](https://github.com/arisu-archive/arona-flatbuffers/issues/91)) ([0705a38](https://github.com/arisu-archive/arona-flatbuffers/commit/0705a3860ca40183d9d95222980eb316432f6120))

## [0.12.0](https://github.com/arisu-archive/arona-flatbuffers/compare/v0.11.0...v0.12.0) (2026-08-24)


### Features

* **apk:** generate schema for 1.93.454564 ([#88](https://github.com/arisu-archive/arona-flatbuffers/issues/88)) ([de6afa7](https://github.com/arisu-archive/arona-flatbuffers/commit/de6afa7462130c9711c1cbe797c5297b1c6a3c55))

## [0.11.0](https://github.com/arisu-archive/arona-flatbuffers/compare/v0.10.0...v0.11.0) (2026-08-24)


### Features

* **python:** add encrypted object API ([#82](https://github.com/arisu-archive/arona-flatbuffers/issues/82)) ([6b1d882](https://github.com/arisu-archive/arona-flatbuffers/commit/6b1d882673c25fd64fece752cadabde7f32d0401))
* **python:** distribute bindings with uv ([#84](https://github.com/arisu-archive/arona-flatbuffers/issues/84)) ([64eae89](https://github.com/arisu-archive/arona-flatbuffers/commit/64eae89d59fea06f2d89b0fb445ade190b592663))


### Bug Fixes

* **release:** sync uv lock version ([37705d3](https://github.com/arisu-archive/arona-flatbuffers/commit/37705d384e273254b1511b0ee59cec035d8a3727))
