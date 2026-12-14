# 翻訳用語集 — 日本語

Reference for keeping the Japanese translation of `app.json` / `api.json` consistent.
Every new string follows these choices. Notes are in English so that non-Japanese
maintainers can apply them; the terms themselves are what the UI shows.

## Conventions

- **Register: です・ます体** for sentences (messages, help, confirmations):
  「保存しました。」「このテンプレートを削除しますか？」. No 敬語 beyond that
  (no いただく / くださいませ), and no politeness the English does not have.
- **Labels, buttons, menus, column headers: noun form, no です・ます**:
  "Save" → 「保存」, "Manage Studies" → 「試験の管理」, "Add activity" → 「アクティビティを追加」.
  Placeholders, dialog titles and buttons stay short: "Select a study" → 「試験を選択」.
  Full-sentence help text and validation messages use 「〜してください」: 「試験を選択してください」.
  Avoid 「治験」 (OSB is not limited to regulatory trials) except in fixed regulatory names (IND, IDE).
- **Tone**: same as English — plain, direct, technical.
- **Punctuation**: full-width 「。」「、」「？」「！」「：」 in Japanese sentences; no full stop on
  labels or buttons. Quotations with 「」 (nested 『』): English 'x' or "x" → 「x」.
  Parentheses: full-width （） around Japanese text, half-width () around Latin-only text.
- **Spacing**: no space between Japanese and Latin words or numbers (「CRFの一覧」,
  「{count}件」), matching the common style of Japanese pharma software. Keep half-width digits
  and Latin letters; never full-width ＡＢＣ / １２３.
- **Katakana long vowel**: JIS Z 8301 / Microsoft style with the final ー
  (「パラメーター」「フォルダー」「ユーザー」「サーバー」).
- **vue-i18n syntax**: keep `{parameters}`, HTML tags and `|` separators exactly. Never add `@`, `{`
  or `}`. Word order changes freely around placeholders: "Used by {count} studies" →
  「{count}件の試験で使用されています」.
- **Plurals**: Japanese has a single plural form, but the `|` count must match English. Repeat the
  same text in every form: "{count} reference | {count} references" →
  「{count}件の参照 | {count}件の参照」. If the English singular form has no `{count}`
  ("1 study"), write the number: 「1件の試験 | {count}件の試験」. Counters: 件 for records and
  items in general, 回 for occurrences, 人 for people.
  Some `|` are not plurals (e.g. "Substance (UNII) | Pharmacological class (MED-RT)",
  'DM:Demographics|DS:Disposition'): translate each part, keep the `|`.
- **Statuses** `Draft`, `Final`, `Retired`: **not translated** (they also come from the API).
  "Change status to Final" → 「ステータスをFinalに変更」.
- **Acronyms kept**: SoA, CRF, CT, ODM, SDTM, ADaM, CDASH, CDISC, UID, ID, NCI, USDM, eCRF, UNII,
  MED-RT… The spelled-out form is translated when written out.
- **CDISC codes** (ARMCD, EPOCH, TSPARMCD…): unchanged.
- **Library and study data stay in English**: CT term values quoted in help (e.g. "Pre Treatment",
  "Investigational", "Collected Value") and template text examples are library content and display
  as they are.

## Terms

Japanese clinical-research usage (ICH E6/E9 Japanese versions, PMDA, CDISC Japan User Group)
wins over a literal translation. Katakana where the industry uses it as is.

| English | 日本語 |
|---|---|
| Study / Studies | 試験 |
| Clinical trial | 臨床試験 |
| Library | ライブラリ |
| Sponsor | スポンサー (「スポンサーライブラリ」「スポンサー定義」). Not 治験依頼者: OSB is not limited to 治験 |
| Activity / activity group / subgroup | アクティビティ / アクティビティグループ / サブグループ (kept to match the OSB/USDM object model; 実施項目 is the usual clinical term) |
| Activity instance / instance class | アクティビティインスタンス / インスタンスクラス |
| Activity item / item class | アクティビティアイテム / アイテムクラス |
| Item / item group / form / collection (CRF, ODM) | アイテム / アイテムグループ / フォーム / コレクション |
| Template / template instance | テンプレート / テンプレートインスタンス |
| Pre-instantiation | 事前インスタンス化 |
| Objective | 目的 |
| Endpoint | 評価項目 (primary / secondary: 主要 / 副次評価項目) |
| Criteria — inclusion / exclusion | 選択基準 / 除外基準 |
| Footnote | 脚注 |
| Visit / unscheduled visit / anchor visit | 来院 / 予定外来院 / 基準来院 |
| Visit window | 来院許容期間 |
| Study day / week | Study Day / Study Week (kept in English; 経過日数 / 経過週数 also seen) |
| Arm / branch / branch arm | 試験群 / ブランチ / ブランチ群 |
| Epoch | エポック (study epoch: 試験エポック) |
| Element | エレメント |
| Cohort | コホート |
| Design matrix | デザインマトリックス |
| Study structure / study design | 試験の構造 / 試験デザイン |
| Codelist | コードリスト |
| Term | 用語 |
| Submission value | 提出値 |
| Preferred name | 推奨名 |
| Controlled terminology | 統制用語 (CDISC CT: CDISC統制用語) |
| CT package / catalogue | CTパッケージ / カタログ |
| Compound | 化合物 |
| Active substance | 有効成分 |
| Pharmaceutical product / medicinal product | 製剤 / 医薬品 |
| Dosage form / route of administration | 剤形 / 投与経路 |
| Strength | 含量 |
| Dose frequency | 投与頻度 |
| Dosing (study compound dosing) | 投与 (study compound dosing: 試験薬の投与). Avoid 治験薬 |
| Unit / unit subset | 単位 / 単位サブセット |
| Protocol / flowchart | プロトコル (also for the document; not 治験実施計画書, as OSB is not limited to 治験) / フローチャート |
| Schedule of Activities | SoA (never spelled out; 試験スケジュール if a Japanese term is needed) |
| Supplier / data supplier | サプライヤー / データサプライヤー |
| Release (study, CT) | リリース |
| Lock / unlock | ロック / ロック解除 |
| Approve / new version | 承認 / 新バージョン |
| Inactivate / reactivate | 無効化 / 再有効化 |
| Version history / change description | バージョン履歴 / 変更内容の説明 |
| Subject / participant / healthy volunteer | 被験者 / 参加者 / 健康志願者 (not 健康被験者: keeps it distinct from 被験者) |
| Randomisation / stratification | 無作為化 / 層別化 (with 化, parallel to 無作為化) |
| Blinding | 盲検化 |
| Baseline | ベースライン |
| Run-in / withdrawal criteria | 導入期の基準 / 中止基準 |
| Time frame | 評価時期 |
| Lag time | ラグタイム |
| INN | INN (国際一般名) |
| Null flavor | Null flavor (not translated) |
| Placeholder (activity) | プレースホルダー |
| Finding / review item (standards import) | 指摘事項 / レビュー項目 |
| Review / reviewed | レビュー / レビュー済み |
| Mapping | マッピング |
| Burden (complexity score) | 負荷 (not 負担, which suggests physical burden) |
| Stepper | ウィザード |
| Site (investigational) | 実施医療機関 (short labels: 施設) |
| Feature flag | 機能フラグ |
| Dashboard / report | ダッシュボード / レポート |
| Table / row / column | 表 / 行 / 列 |
| Audit trail | 監査証跡 |
| Data specification | データ仕様 |
| Data standard | データ標準 |
| Administration (app section) | 管理 |
| Preferences | 設定 |

## UI actions

| English | 日本語 |
|---|---|
| Save / Cancel / Close | 保存 / キャンセル / 閉じる |
| Add / Create / Edit / Delete / Remove | 追加 / 作成 / 編集 / 削除 / 除外 (from a list: 「リストから除外」) |
| Copy / Clone | コピー / 複製 |
| View / Show / Hide | 閲覧 / 表示 / 非表示 (「〜ビュー」for view modes) |
| Select / Search / Filter / Reset | 選択 / 検索 / フィルター / リセット |
| Back / Next / Continue / Submit | 戻る / 次へ / 続行 / 送信 |
| Import / Export / Upload / Download | インポート / エクスポート / アップロード / ダウンロード |
| Yes / No / OK | はい / いいえ / OK |
| All (filter) | すべて |
| Loading… | 読み込み中… |
| No data available | データがありません |
| Are you sure…? | 〜しますか？ (「本当に〜しますか？」for critical actions) |
| … successfully (toasts) | 〜しました (「試験を作成しました」, not 「正常に作成されました」) |

## API field labels (`api.json`)

Generated by `node scripts/translateApiFields.mjs ja` from the English keys and the
`_api-field-names.json` dictionary. Japanese puts the containing field first and joins with の
(`reverseOrder`, `joiner`): "Name of After Value #{b} of Actions #{a}" →
「アクション#{a}の変更後の値#{b}の名前」. Names in the dictionary are nouns, without particles.
After a regeneration of `en/api.json`, fill in the dictionary (the script lists missing names),
then run the script again.
