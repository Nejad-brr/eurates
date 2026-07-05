# Cours — Jalon 1 : Construire une courbe de taux, de zéro

*Document accompagnant `eurates/conventions/`, `eurates/curves/` et `eurates/instruments/linear.py`. Ce cours est écrit pour être compris sans aucune connaissance préalable en finance : on part de l'intuition la plus simple, puis on descend progressivement vers les approches financières et mathématiques rigoureuses. C'est la fondation de tout le projet — les jalons 2, 3 et 4 s'appuient entièrement sur ce qui est construit ici.*

---

## 0. L'idée en une phrase

Tout le jalon 1 répond à une seule question : **combien vaut, aujourd'hui, de l'argent qu'on recevra dans le futur ?** Une fois qu'on sait répondre à ça pour n'importe quelle date future, on peut donner un prix à presque tout : un prêt, une obligation, un swap. La « courbe de taux » est simplement l'objet mathématique qui encode cette réponse pour toutes les dates à la fois.

---

## PARTIE I — L'intuition (aucune finance requise)

### 1. La valeur temps de l'argent

Imaginez qu'on vous propose deux choses : **1 000 € aujourd'hui**, ou **1 000 € dans dix ans**. Tout le monde préfère aujourd'hui. Pourquoi ? Trois raisons simples :

- **Vous pourriez le placer.** 1 000 € placés aujourd'hui à 2 % par an deviennent ~1 219 € dans dix ans. Donc 1 000 € dans dix ans valent *moins* que 1 000 € aujourd'hui — il en faudrait 1 219 dans dix ans pour être indifférent.
- **L'inflation** ronge le pouvoir d'achat : 1 000 € achètent moins de choses dans dix ans.
- **Le risque** : « dans dix ans » est incertain ; « aujourd'hui » est sûr.

Cette préférence pour le présent a un nom : la **valeur temps de l'argent** (*time value of money*). Elle est la brique fondamentale de toute la finance de marché.

### 2. Le facteur d'actualisation : le « taux de change » entre demain et aujourd'hui

Puisque 1 € futur vaut moins que 1 € présent, il existe un nombre qui fait la conversion. On l'appelle le **facteur d'actualisation** (*discount factor*), noté **P(0, t)** : c'est la valeur *aujourd'hui* de la promesse de recevoir **1 € à la date t**.

Par exemple, si P(0, 10 ans) = 0,82, cela veut dire : « recevoir 1 € dans dix ans vaut 0,82 € aujourd'hui ». C'est un taux de change temporel. Deux propriétés évidentes :

- **P(0, 0) = 1** : 1 € tout de suite vaut 1 €.
- **P décroît avec t** : plus c'est loin, moins ça vaut aujourd'hui.

{{IMAGE:figs_jalon1/01_valeur_temps.png|À gauche : la valeur aujourd'hui de 1 € promis, selon l'échéance. À droite : la courbe complète des facteurs d'actualisation issue de notre modèle — elle part de 1 et décroît continûment.}}

La courbe de droite, c'est déjà le cœur du jalon 1. Tout ce qui suit sert à **la construire proprement** à partir de ce que le marché nous donne, et à savoir la manipuler.

### 3. Actualiser, c'est donner un prix

Une fois qu'on a la courbe P(0, t), donner un prix à n'importe quel ensemble de flux futurs devient de l'arithmétique. Un actif qui paie des montants C₁, C₂, …, Cₙ aux dates t₁, …, tₙ vaut aujourd'hui :

```
Prix = C₁·P(0,t₁) + C₂·P(0,t₂) + ... + Cₙ·P(0,tₙ)
```

On multiplie chaque flux futur par son facteur d'actualisation, et on somme. C'est **tout** le principe de la valorisation. La difficulté n'est jamais cette somme — c'est d'obtenir les bons P(0, t). D'où le jalon 1.

---

## PARTIE II — Parler le langage des taux

### 4. Du facteur d'actualisation au taux d'intérêt

Les gens de marché ne disent pas « le facteur d'actualisation à dix ans est 0,82 ». Ils disent « le taux dix ans est à 2 % ». Un **taux** est juste une autre façon d'exprimer le même facteur d'actualisation. Le lien, dans la convention la plus propre mathématiquement (composition **continue**) :

```
P(0, t) = e^(−z(t)·t)      ⟺      z(t) = −ln P(0,t) / t
```

où **z(t)** est le **taux zéro-coupon** de maturité t. « Zéro-coupon » parce qu'il correspond à un placement qui ne verse rien jusqu'à l'échéance (aucun coupon intermédiaire), juste 1 € à la fin.

> Pourquoi la composition continue et pas annuelle (P = 1/(1+z)ᵗ) ? Parce qu'elle rend les maths additives : les taux continus s'additionnent proprement sur des périodes successives, la dérivée est simple, et il n'y a pas d'ambiguïté de fréquence de composition. C'est la convention interne de la librairie ; on convertit vers les conventions de marché seulement à l'interface.

### 5. La même courbe, trois visages

Il y a trois façons équivalentes de regarder exactement la même information. C'est une source de confusion classique pour les débutants, donc autant la lever tout de suite :

1. **Le facteur d'actualisation P(0, t)** — le « prix » de 1 € futur. Décroissant de 1 vers 0.
2. **Le taux zéro z(t)** — le rendement moyen d'un placement de 0 à t. C'est P vu « en pourcentage annualisé ».
3. **Le taux forward f(t)** — le taux instantané *à* la date t, vu d'aujourd'hui. Mathématiquement f(t) = −d ln P / dt : c'est la pente locale de −ln P.

{{IMAGE:figs_jalon1/02_trois_visages.png|Les trois représentations de la courbe ESTR de notre modèle. Elles contiennent strictement la même information — on passe de l'une à l'autre par les formules ci-dessus. Le taux zéro est une moyenne des forwards ; c'est pourquoi la courbe des forwards (à droite) est plus « nerveuse ».}}

**L'analogie à retenir** : si P est la *distance parcourue*, alors z est la *vitesse moyenne* depuis le départ, et f est la *vitesse instantanée* à un instant donné. Le forward est la quantité la plus riche (il révèle ce que le marché anticipe période par période), et c'est lui qui trahira le plus vite un défaut d'interpolation (voir Partie VI).

---

## PARTIE III — Les instruments qui font le marché

Le marché ne nous vend pas des « facteurs d'actualisation ». Il cote des **instruments** : des contrats standardisés dont le prix révèle *indirectement* la courbe. Le jalon 1 en implémente trois.

### 6. Le dépôt et le swap

- **Le dépôt** (*deposit*) : je prête de l'argent aujourd'hui, on me rend le capital + les intérêts à une date future proche. Le plus simple. Il ancre le *court terme* de la courbe.

- **Le swap de taux** (*interest rate swap*, IRS) : le pilier du marché. Deux contreparties **échangent deux flux d'intérêts** sur un notionnel commun. L'une paie un **taux fixe** K (le même chaque année) ; l'autre paie un **taux variable** (l'Euribor, qui bouge à chaque période). On n'échange jamais le notionnel — juste les intérêts.

{{IMAGE:figs_jalon1/03_swap_flux.png|Anatomie d'un swap. La jambe fixe (bleu) verse un coupon constant K. La jambe variable (orange) suit l'indice Euribor, ici en hausse. Le « taux de swap » coté par le marché est la valeur de K qui rend les deux jambes exactement de même valeur aujourd'hui.}}

### 7. Le concept central : le taux de swap « au pair »

Voici l'idée qui débloque tout. Quand le marché « cote le swap 10 ans à 2,47 % », ce 2,47 % est le **taux fixe K qui rend le swap gratuit à l'entrée** : la valeur actuelle de la jambe fixe égale exactement celle de la jambe variable, donc personne ne paie personne pour entrer. On l'appelle le **taux par** (*par rate*).

Mathématiquement, en notant A l'**annuité** (la valeur actualisée de 1 € payé chaque année sur la jambe fixe, A = Σᵢ τᵢ P(0, Tᵢ)) et PV_var la valeur de la jambe variable :

```
Taux par  K* = PV_variable / A
```

**Pourquoi c'est génial** : cette équation relie une quantité *observable* (K*, coté par le marché) à des quantités *inconnues* (les P(0, Tᵢ) cachés dans A et PV_var). Chaque swap coté est donc une **équation** dont les inconnues sont les facteurs d'actualisation. Avec assez de swaps, on a assez d'équations pour résoudre toute la courbe. C'est exactement le bootstrapping (Partie IV).

### 8. Approfondissement : l'astuce du télescopage OIS

*(Cette section est plus technique — un débutant peut la survoler et y revenir.)*

L'**OIS** (*Overnight Indexed Swap*) est un swap dont la jambe variable suit le taux au jour le jour (l'€STR en euro). Sa jambe variable a une propriété magique : sa valeur actualisée **se télescope**. En composant les taux jour après jour sur la courbe de discount elle-même, tous les termes intermédiaires s'annulent et il reste :

```
PV_variable (OIS) = P(0, t_début) − P(0, t_fin)
```

C'est la différence de deux facteurs d'actualisation, rien de plus. Cette simplification (démontrée dans la docstring de `OvernightIndexSwap`) rend le pricing OIS trivial et fait de l'€STR la brique naturelle pour construire la courbe d'actualisation. **Exercice recommandé** : redémontre ce télescopage sur papier avec trois périodes — c'est une question d'entretien classique.

---

## PARTIE IV — Construire la courbe : le bootstrapping

### 9. Le problème

On a d'un côté ce que le marché donne — une poignée de **taux par cotés** (le swap 1 an, 2 ans, 5 ans, 10 ans, 30 ans…). On veut de l'autre côté la **courbe continue P(0, t)** pour *toutes* les dates. Le bootstrapping est le procédé qui passe de l'un à l'autre.

{{IMAGE:figs_jalon1/04_bootstrap.png|À gauche : les données brutes du marché — un taux par instrument liquide. À droite : la courbe continue que le bootstrap construit. Les points rouges (les « piliers ») repricent exactement les quotes cotées ; entre eux, la courbe interpole.}}

### 10. L'approche naïve (séquentielle) et pourquoi on ne la retient pas

L'approche des manuels : résoudre pilier par pilier. Le swap 1 an ne dépend que du point 1 an → on le résout. Le swap 2 ans dépend des points 1 an (déjà connu) et 2 ans → on résout le 2 ans. Et ainsi de suite. Ça marche, mais ça a un défaut fatal dès qu'on utilise une interpolation *non locale* (Partie VI) : le taux par du swap 2 ans peut alors dépendre aussi de points *au-delà* de 2 ans, et l'ordre séquentiel devient faux.

### 11. L'approche retenue : moindres carrés global

Notre `bootstrap()` résout **tous les piliers simultanément**. On pose comme inconnues les valeurs de ln P à chaque date pilier, et on cherche le vecteur qui **reprice toutes les quotes en même temps** :

```
min  Σᵢ [ taux_par_modèle_i(courbe) − quote_marché_i ]²
```

C'est un problème de moindres carrés (résolu par `scipy.optimize.least_squares`). Avec autant d'instruments que de piliers, le système est carré et le solveur amène les résidus à zéro numérique : **chaque instrument de calibration reprice exactement** (à moins de 0,01 point de base dans nos tests).

Trois raisons de préférer le global au séquentiel — à savoir réciter :

1. **Agnostique à l'interpolation** : indispensable dès que le schéma est non local.
2. **Instruments qui se chevauchent** gérés naturellement (dépôts + swaps qui couvrent les mêmes maturités).
3. **Le Jacobien** ∂(taux par)/∂(piliers) que le solveur calcule sera réutilisé tel quel au jalon 4 pour convertir le risque en sensibilités aux instruments de marché.

---

## PARTIE V — Le monde multi-courbes

### 12. Pourquoi une seule courbe ne suffit plus

Avant 2008, on utilisait une seule courbe pour tout. La crise a révélé une faille : prêter au jour le jour (quasi sans risque) et prêter à 6 mois (l'emprunteur peut faire défaut d'ici là) ne sont plus le même taux. Un **écart** est apparu et n'a jamais disparu. Depuis, on sépare rigoureusement **deux rôles** :

- **La courbe d'actualisation** (*discounting*) : celle qui donne les « vrais » P(0, t), le prix du temps quasi sans risque. En euro, c'est la courbe **€STR** (le taux au jour le jour).
- **La courbe de projection** : celle qui sert *uniquement* à calculer les taux Euribor futurs (les flux de la jambe variable). En euro, la courbe **Euribor 6M**.

### 13. Le « basis » : le prix du risque bancaire

Les forwards Euribor sont systématiquement *au-dessus* des forwards €STR : c'est le **basis**, la rémunération du risque de crédit et de liquidité bancaire sur 6 mois versus au jour le jour. Il est toujours positif.

{{IMAGE:figs_jalon1/05_multicourbe.png|À gauche : les deux courbes de notre modèle, chacune avec son rôle. À droite : le basis Euribor 6M − €STR, toujours positif. Notre test `test_multi_curve_basis_is_positive` vérifie cette propriété économique.}}

**Comment on construit les deux dans le bon ordre** : d'abord la courbe €STR (à partir des OIS). Puis la courbe Euribor, en calibrant sur les swaps Euribor **tout en actualisant les flux avec la courbe €STR déjà figée**. C'est le sens du paramètre `discount_curve` passé au second `bootstrap()`. La courbe Euribor est une courbe de « pseudo-facteurs d'actualisation » : ses P n'ont pas d'interprétation de prix, ils ne servent qu'à générer les forwards de l'indice via F = (P(t₁)/P(t₂) − 1)/τ.

---

## PARTIE VI — L'interpolation : le choix caché qui compte

### 14. Le problème

Le bootstrap fixe la courbe *aux piliers* (1 an, 2 ans, 5 ans…). Mais entre deux piliers — disons à 3 ans et 4 mois — il faut bien **interpoler**. Ce choix, invisible dans les prix des instruments de calibration (ils repricent exactement quel que soit le schéma), a un impact énorme sur les forwards, donc sur tout ce qui est sensible aux forwards (le carry, les produits dérivés des jalons suivants).

### 15. Les deux schémas implémentés

On interpole toujours sur **ln P(t)**. Deux options :

- **Log-linéaire** (défaut) : ln P linéaire par morceaux. Conséquence : les **forwards sont constants par morceaux** (une fonction en escalier). Avantage : robuste, sans arbitrage par construction (P reste positif et décroissant), local (bumper une quote ne bouge que localement). Inconvénient : les forwards ont des sauts aux piliers (aspect « escalier »).

- **Cubique monotone** (PCHIP) : ln P interpolé par splines cubiques monotones. Forwards **lisses et continus**. Inconvénient : non local (bumper une quote déforme les forwards sur les piliers voisins).

{{IMAGE:figs_jalon1/../examples/forwards_interpolation.png|Le graphe central du jalon 1 : les forwards instantanés €STR sous les deux schémas. Les deux repricent EXACTEMENT les mêmes quotes (les points noirs, les piliers, coïncident) mais impliquent des forwards très différents ENTRE les piliers. C'est le compromis lissage/localité de Hagan & West (2006).}}

### 16. La leçon : le risque de modèle

Ce graphe est la meilleure illustration d'un concept subtil : **deux modèles peuvent repricer parfaitement le marché coté et pourtant donner des prix différents pour ce qui n'est pas coté.** L'interpolation est un choix de modèle, pas un détail numérique. Notre test `test_interpolation_changes_forwards_not_calibration` verrouille exactement cette idée : mêmes P aux piliers, forwards différents entre eux.

---

## PARTIE VII — Les conventions : le diable est dans les détails

### 17. Pourquoi une couche entière pour les dates

Une erreur d'un jour sur une annuité de 30 ans se chiffre en centimes par 100 € de notionnel — sur des milliards, ça compte. Le jalon 1 consacre donc un module entier (`conventions/`) à trois choses que les débutants sous-estiment toujours :

- **Le décompte des jours** (*day count*) : combien vaut « une demi-année » ? Ça dépend de la convention. ACT/360 (jours réels / 360, pour l'Euribor et l'€STR), ACT/365F (pour le temps de courbe), 30E/360 (chaque mois compte 30 jours, pour la jambe fixe EUR).

{{IMAGE:figs_jalon1/06_conventions.png|La MÊME période calendaire (1er janvier → 1er juillet) donne trois « durées » différentes selon la convention. Multiplié par un taux et un gros notionnel, l'écart n'est pas anodin.}}

- **Le calendrier** (*business days*) : un flux tombant un samedi ou un jour férié TARGET est décalé au jour ouvré suivant (convention *modified following* : on avance, sauf si on change de mois, auquel cas on recule).

- **Les échéanciers** (*schedules*) : la liste des dates de paiement d'un swap, roulée à rebours depuis l'échéance avec un éventuel « stub » (période courte) en début.

### 18. La règle d'or : séparer les deux notions de temps

Le piège numéro un des librairies amateurs : mélanger le **temps d'accrual** (propre à chaque jambe : ACT/360 ou 30E/360, pour calculer les intérêts) et le **temps de courbe** (toujours ACT/365F, pour mesurer les échéances dans P(0, t)). Notre code les sépare explicitement : l'objet `Curve` mesure toujours le temps en ACT/365F ; chaque instrument choisit sa convention d'accrual. Cette discipline, à elle seule, évite une classe entière de bugs.

---

## PARTIE VIII — Validation et rôle dans le projet

### 19. Les tests d'acceptation *sont* la définition de « terminé »

Le jalon 1 n'est « fait » que quand :

- chaque instrument de calibration reprice à **moins de 0,01 point de base**, sous les deux interpolations ;
- les facteurs d'actualisation sont **strictement décroissants** (pas d'arbitrage) ;
- le **basis Euribor/€STR est positif** (cohérence économique) ;
- les deux interpolations donnent les **mêmes P aux piliers** mais des forwards différents entre eux.

Ces tests ne sont pas un ajout cosmétique : ils encodent les propriétés financières et mathématiques que la courbe *doit* avoir, et ils tournent à chaque modification.

### 20. Ce que le jalon 1 débloque

Tout le reste. Le jalon 2 (swaptions, SABR) a besoin des **forwards** de taux de swap, calculés sur ces courbes. Le jalon 3 (CMS) réplique par des swaptions dont le pricing repose sur l'**actualisation** €STR. Le jalon 4 (risque) réutilise le **Jacobien du bootstrap**. Sans une courbe correcte, propre et testée, rien au-dessus ne tient. Le jalon 1 est modeste en apparence mais c'est la dalle de béton sur laquelle repose l'immeuble.

---

## FAQ d'entretien (réponses en deux phrases)

**C'est quoi un facteur d'actualisation ?** La valeur aujourd'hui de 1 € reçu à une date future ; il vaut 1 à t=0 et décroît avec la maturité. Toute valorisation est une somme de flux futurs multipliés par leur facteur d'actualisation.

**Facteur d'actualisation, taux zéro, forward : quelle différence ?** C'est la même information sous trois formes : P est le prix de 1 € futur, z(t) = −ln P / t est le rendement moyen jusqu'à t, et f(t) = −d ln P / dt est le taux instantané en t. Distance, vitesse moyenne, vitesse instantanée.

**C'est quoi le taux par d'un swap ?** Le taux fixe qui rend le swap sans valeur à l'entrée, c'est-à-dire tel que la jambe fixe et la jambe variable ont la même valeur actuelle. C'est ce que le marché cote, et chaque swap coté est une équation sur les facteurs d'actualisation.

**Pourquoi un bootstrap global plutôt que séquentiel ?** Parce qu'avec une interpolation non locale le taux par d'un instrument dépend de piliers postérieurs, ce qui casse l'ordre séquentiel ; le moindres carrés global est agnostique à l'interpolation et fournit le Jacobien pour le risque.

**Pourquoi deux courbes (multi-courbes) ?** Depuis 2008, prêter au jour le jour et prêter à 6 mois ne sont plus le même taux : on actualise sur la courbe €STR (quasi sans risque) et on projette l'indice sur la courbe Euribor. L'écart entre les deux, le basis, est le prix du risque bancaire et il est toujours positif.

**Deux interpolations repricent le marché exactement — comment peuvent-elles donner des prix différents ?** Elles coïncident aux piliers cotés mais diffèrent entre eux ; tout produit sensible aux forwards inter-piliers (carry, dérivés) verra la différence. L'interpolation est un choix de modèle, source de risque de modèle.

**Pourquoi séparer temps d'accrual et temps de courbe ?** Le temps d'accrual (ACT/360, 30E/360) sert à calculer des intérêts et diffère selon la jambe ; le temps de courbe (ACT/365F) sert à situer les échéances dans P(0, t). Les mélanger est le bug classique des librairies maison.

---

## Exercices sur le code

1. **Vérifie la valeur temps** : prends P(0, 10 ans) de la courbe €STR, calcule le taux zéro correspondant par z = −ln P / 10, et vérifie qu'il correspond bien au taux affiché par `zero_rate(10.0)`.
2. **Redémontre le télescopage OIS** (Partie III, §8) sur papier avec trois périodes, puis retrouve dans le code que `OvernightIndexSwap.par_rate` n'utilise que P(début) − P(fin) au numérateur.
3. **Casse une convention** : remplace ACT/365F par ACT/360 dans le temps de courbe et observe de combien les taux zéro se décalent. Comprends pourquoi c'est faux mais « presque juste ».
4. **Interpolation** : bootstrappe la courbe sous les deux schémas, trace les forwards instantanés (comme la figure du §15) et vérifie numériquement que les P coïncident aux piliers mais divergent entre eux.
5. **Robustesse du solveur** : change `initial_rate_guess` dans `bootstrap()` de 0,02 à 0,10 et vérifie que la courbe finale ne bouge pas. Pourquoi le point de départ n'a-t-il pas d'importance ? (Indice : le problème est convexe et sur-déterminé à zéro résidu.)
6. **Question ouverte** : notre bootstrap utilise autant d'instruments que de piliers (système carré). Que se passerait-il avec *plus* d'instruments que de piliers ? (Indice : le système devient sur-déterminé, les résidus ne sont plus nuls, et on fait du *fitting* de courbe plutôt que du bootstrap exact — la porte vers les méthodes de lissage type spline pénalisée.)

---

## Références

- Hagan & West (2006), *Interpolation Methods for Curve Construction*, Applied Mathematical Finance — le papier de référence sur le compromis d'interpolation.
- Bianchetti & Carlicchi (2011), *Interest Rates After The Credit Crunch: Multiple-Curve Vanilla Derivatives and SABR* — la construction multi-courbes post-2008.
- Andersen & Piterbarg, *Interest Rate Modeling*, vol. I — le chapitre sur la construction de courbes.
- Documentation BCE : « Euro short-term rate (€STR) » et « Euro area yield curves » — les données publiques et leur méthodologie.
