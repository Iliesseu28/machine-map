# machine-map

**Tout ce qui tourne, dort ou prend de la place sur un ordinateur ou un serveur, sur une seule page de rectangles, en direct.** Windows, macOS et Linux.

Plus le rectangle est grand, plus la chose prend de place. Pas de liste à faire défiler, pas de jargon : chaque élément a un nom clair, un logo et une phrase qui dit à quoi il sert.

![La carte : chaque projet d'un serveur est un rectangle, avec la place libre à droite](docs/images/map.png)

*Toutes les images montrent le serveur inventé de `python3 -m machinemap demo`.* [In English](README.md)

## Donne-le à ton IA

Ce projet est fait pour être confié à une IA qui code (Claude Code, Codex, Cursor...). Elle installe la page, puis écrit ce qu'aucun programme ne peut deviner : à quoi **te** sert chaque script et chaque conteneur.

> Clone https://github.com/Iliesseu28/machine-map, lis AGENTS.md et construis mon tableau de bord sur cette machine, de bout en bout, en français.

[AGENTS.md](AGENTS.md) dit à l'IA quoi lancer, quoi écrire, quoi vérifier, et ce qu'elle doit te demander avant.

## Ou fais-le toi-même

Il faut Python 3.9 ou plus récent, et rien d'autre : aucun paquet, aucun compte, aucune base de données.

```sh
git clone https://github.com/Iliesseu28/machine-map
cd machine-map
python3 -m machinemap demo --lang fr   # un serveur inventé, pour visiter : http://localhost:8098
python3 -m machinemap sizes            # mesure les disques, une à plusieurs minutes
python3 -m machinemap check            # ce que la page montrerait, comparé à ce que contient ta machine
python3 -m machinemap icons            # les logos
python3 -m machinemap install          # démarre avec la machine : http://localhost:8099
```

Sous Windows, écris `python` au lieu de `python3`. Sur un serveur Linux, lance-le en administrateur (`sudo`) : sinon les conteneurs et les fichiers des autres comptes restent cachés. Pour la page en français, mets `{"lang": "fr"}` dans `~/.machine-map/config.json` avant `install`. `python3 -m machinemap uninstall` l'arrête pour de bon et garde tes réglages.

## Ce que tu vois

| Page | La question à laquelle elle répond |
|---|---|
| **Accueil** | Tout va bien ? Combien reste-t-il de disque, de mémoire et de processeur ? Une barre par disque, disques externes compris |
| **Carte** | Qu'est-ce qui prend la place ? Par dossier, par type, par âge, les gros fichiers, les doublons, ce qui est récupérable |
| **Rediffusion** | Qu'est-ce qui tournait quand la machine a ralenti ? Une journée se rejoue minute par minute |
| **Nuit** | Quelles tâches sont passées pendant ton sommeil, et combien de temps ont-elles pris ? |
| **Alertes** | Ce qui est en panne ou va l'être, pourquoi, et quoi faire |

**Les disques externes** (SSD, disque dur, clé USB) sont trouvés tout seuls. Chacun a sa barre et sa carte. Débranché, il reste affiché en gris avec ce qu'il contenait.

## Tes données restent chez toi

- **Il ne fait que lire.** Il n'arrête, ne change et ne supprime jamais rien.
- **Il reste sur la machine.** La page n'écoute que sur `127.0.0.1` (l'adresse interne de l'ordinateur). Aucun compte, aucune statistique.
- **Une seule commande utilise Internet** : `icons` demande les logos des programmes trouvés à [Dashboard Icons](https://github.com/homarr-labs/dashboard-icons), par leur nom public. `icons --offline` ne prend que ceux de la machine. La démo fait de même pour ses programmes inventés, sauf avec `--offline`. Rien d'autre ne sort, sauf si tu branches toi-même n8n ou une autre machine.
- Tes noms, tes règles et ton historique vivent dans `~/.machine-map`, jamais dans ce dossier.

Pour l'ouvrir d'ailleurs, passe par un tunnel SSH ou un réseau privé comme Tailscale ([explications en anglais](docs/PROTOCOL.md#opening-it-from-elsewhere)). Ne le mets pas sur Internet : il dit tout de ta machine.

## Pour aller plus loin (en anglais)

[Réglages, règles et connecteurs](docs/SETTINGS.md) · [Protocole](docs/PROTOCOL.md) · [Licences des éléments repris](THIRD_PARTY_NOTICES.md) · [Licence MIT](LICENSE)
