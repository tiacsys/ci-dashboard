<!-- SPDX-FileCopyrightText: 2026 TiaC Systems -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Libraries of the page

Unchanged files from the npm registry. The page loads nothing from other servers.

| File | Package | Version | SHA-256 |
|---|---|---|---|
| `vue.runtime.global.prod.js` | `vue`, `dist/` | 3.5.48 | `b93c5446c81308ef57e527a3195987ab739e401ea11ce41217c71665f9c74b7a` |
| `chart.umd.min.js` | `chart.js`, `dist/` (with `@kurkle/color`) | 4.6.4 | `372b48e7d4d88925b6209150e6089664f6fa8665bddf265d9996498c4d9f1f2f` |

Vue is the build without the template compiler. So the page needs no `unsafe-eval`, and the
page code uses render functions, not templates. To update, replace a file and its row in this table. A test compares the
checksums.
