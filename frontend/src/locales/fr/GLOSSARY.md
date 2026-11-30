# Glossaire de traduction — français

Référence pour garder la traduction de `app.json` / `api.json` cohérente.
Toute nouvelle chaîne doit suivre ces choix.

## Conventions

- **Vouvoiement** partout. Impératif à la 2ᵉ personne du pluriel : « Sélectionnez… », « Saisissez… ».
- **Casse de phrase** : seule la première lettre (et les noms propres / acronymes) en majuscule.
  « Manage Studies » → « Gérer les études ».
- **Ton** : identique à l'anglais — sobre, direct, technique. Ne pas ajouter de formules de politesse
  absentes de l'original.
- **Typographie** : espace insécable (U+00A0) avant `:` `;` `?` `!` et à l'intérieur des guillemets
  « … ». Les citations entre apostrophes anglaises ('x') deviennent « x ».
- **Syntaxe vue-i18n** : conserver à l'identique les `{paramètres}`, les balises HTML et les
  séparateurs de pluriel `|` (même nombre de formes). Ne jamais introduire `@`, `{` ni `}` littéraux.
- **Statuts** `Draft`, `Final`, `Retired` : **non traduits** (ils proviennent aussi de l'API).
  « Change status to Final » → « Passer au statut Final ».
- **Acronymes conservés** : SoA, CRF, CT, ODM, SDTM, ADaM, CDASH, CDISC, UID, ID, NCI, USDM, eCRF…
  La forme développée est traduite quand elle est écrite en toutes lettres.
- **Codes CDISC** (ARMCD, EPOCH, TSPARMCD…) : inchangés.

## Termes

| Anglais | Français |
|---|---|
| Study / Studies | Étude / études |
| Library | Bibliothèque |
| Sponsor | Promoteur (« bibliothèque promoteur », « défini par le promoteur ») |
| Activity / Activity group / subgroup | Activité / groupe / sous-groupe d'activités |
| Activity instance / instance class | Instance d'activité / classe d'instance d'activité |
| Activity item / item class | Item d'activité / classe d'item d'activité |
| Item / Item group / Form / Collection (CRF, ODM) | Item / groupe d'items / formulaire / collection |
| Template / template instance | Modèle / instance de modèle |
| Pre-instantiation | Pré-instanciation |
| Objective | Objectif |
| Endpoint | Critère d'évaluation |
| Criteria — inclusion / exclusion | Critères d'inclusion / de non-inclusion |
| Footnote | Note de bas de page |
| Visit / unscheduled visit / anchor visit | Visite / visite non planifiée / visite d'ancrage |
| Visit window | Fenêtre de visite |
| Study day / week | Jour / semaine d'étude |
| Arm / Branch / Branch arm | Bras / branche / bras de branche |
| Epoch | Période |
| Element | Élément |
| Cohort | Cohorte |
| Design matrix | Matrice de conception |
| Codelist | Liste de codes |
| Term | Terme |
| Submission value | Valeur de soumission |
| Preferred name | Nom préféré |
| Controlled terminology | Terminologie contrôlée |
| CT package / catalogue | Package CT / catalogue |
| Compound | Composé |
| Active substance | Substance active |
| Pharmaceutical product / medicinal product | Produit pharmaceutique / médicament |
| Dosage form / route of administration | Forme pharmaceutique / voie d'administration |
| Strength | Dosage |
| Dose frequency | Fréquence d'administration |
| Unit / unit subset | Unité / sous-ensemble d'unités |
| Protocol / Flowchart | Protocole / organigramme |
| Supplier / data supplier | Fournisseur / fournisseur de données |
| Release (study, CT) | Publication |
| Lock / unlock | Verrouiller / déverrouiller |
| Approve / New version | Approuver / nouvelle version |
| Inactivate / reactivate | Désactiver / réactiver |
| Version history / change description | Historique des versions / description de la modification |
| Subject / participant / healthy volunteer | Sujet / participant / volontaire sain |
| Randomisation / stratification | Randomisation / stratification |
| Feature flag | Indicateur de fonctionnalité |
| Dashboard | Tableau de bord |
| Table / row / column | Tableau / ligne / colonne |
| Time frame | Délai |
| Dosing (study compound dosing) | Administration (administration de composé d'étude) |
| Run-in / withdrawal criteria | Critères de période de pré-inclusion / de sortie d'étude |
| Baseline | Référence (visite de référence, inclusion pour « age at baseline ») |
| Lag time | Temps de latence |
| INN | DCI |
| Null flavor | Null flavor (non traduit) |
| Placeholder (activity) | Emplacement réservé / activité réservée |
| Finding / review item (standards import) | Constat / élément de revue |
| Review / reviewed | Revue, examiner / revu, examiné |
| Upload | Charger |
| Mapping | Mapping |
| Burden (complexity score) | Charge |
| Stepper | Assistant |
| Site (investigational) | Centre |

Les valeurs de terminologie contrôlée (CT) citées dans les aides (par ex. « Pre Treatment »,
« Investigational », « Collected Value ») et les exemples de texte de modèles restent en anglais :
ce sont des données de la bibliothèque, qui s'affichent telles quelles.

## Actions de l'interface

| Anglais | Français |
|---|---|
| Save / Cancel / Close | Enregistrer / Annuler / Fermer |
| Add / Create / Edit / Delete / Remove | Ajouter / Créer / Modifier / Supprimer / Retirer |
| Copy / Clone | Copier / Cloner |
| View / Show / Hide | Afficher / Afficher / Masquer |
| Select / Search / Filter / Reset | Sélectionner / Rechercher / Filtrer / Réinitialiser |
| Back / Next / Continue / Submit | Retour / Suivant / Continuer / Valider |
| Import / Export / Upload / Download | Importer / Exporter / Charger / Télécharger |
| Yes / No / OK | Oui / Non / OK |

## Libellés de champs de l'API (`api.json`)

Générés par `node scripts/translateApiFields.mjs fr` à partir des clés anglaises et du
dictionnaire `_api-field-names.json` : « Name of After Value #{b} of Actions #{a} » →
« Nom de valeur après n°{b} d'actions n°{a} ». Après une régénération de `en/api.json`,
compléter le dictionnaire (le script liste les noms manquants) puis relancer le script.
