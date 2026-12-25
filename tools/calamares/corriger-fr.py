#!/usr/bin/env python3
"""Corrige la traduction française de Calamares 3.3.14 et compile calamares_fr.qm.

Usage : corriger-fr.py <calamares_fr.ts d'origine> <dossier de ce dépôt> [lrelease]

Calamares cherche /usr/share/calamares/lang/calamares_fr.qm avant la traduction
intégrée à son binaire (Retranslator.cpp, tryLoad). Le fichier doit donc être
complet. Seules les chaînes ci-dessous changent ; toute chaîne introuvable ou
déjà différente arrête le script.
"""
import re
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

B, FB = "<strong>", "</strong>"
# (contexte, source, traduction d'origine ou None si absente, nouvelle traduction)
FIX = [
    # Dialogue de confirmation avant effacement
    ("Calamares::ViewManager", "Go &Back", "Continuer &Retour", "&Retour"),
    ("Calamares::ViewManager", "&Install Now", "&Installer Maintenant", "&Installer maintenant"),
    ("Calamares::ViewManager",
     f"The %1 installer is about to make changes to your disk in order to install %2.<br/>{B}You will not be able to undo these changes.{FB}",
     f"L'installateur %1 est sur le point de procéder aux changements sur le disque afin d'installer %2.<br/> {B}Vous ne pourrez pas annuler ces changements.{B}",
     f"L'installateur d'%1 est sur le point de procéder aux changements sur le disque afin d'installer %2.<br/> {B}Vous ne pourrez pas annuler ces changements.{FB}"),
    ("Calamares::ViewManager", "Cancel the installation process without changing the system.",
     "Annulez le processus d'installation sans changer de système.",
     "Annuler l'installation sans modifier le système."),
    # Élisions : %1 vaut toujours « Agentic OS… » dans ces chaînes
    ("Config", "<h1>Welcome to the %1 installer</h1>",
     "<h1>Bienvenue dans l'installateur de %1</h1>", "<h1>Bienvenue dans l'installateur d'%1</h1>"),
    ("Config", "The installation of %1 is complete.",
     "L'installation de %1 est terminée.", "L'installation d'%1 est terminée."),
    ("Config", "The installation of %1 did not complete successfully.",
     "L’installation de %1 n’a pas abouti.", "L'installation d'%1 n'a pas abouti."),
    ("FinishedPage",
     "<h1>All done.</h1><br/>%1 has been installed on your computer.<br/>You may now restart into your new system, or continue using the %2 Live environment.",
     "<h1>Installation terminée.</h1><br/>%1 a été installé sur votre ordinateur.<br/>Vous pouvez redémarrer sur le nouveau système, ou continuer d'utiliser l'environnement actuel %2 .",
     "<h1>Installation terminée.</h1><br/>%1 a été installé sur votre ordinateur.<br/>Vous pouvez redémarrer sur le nouveau système, ou continuer d'utiliser l'environnement actuel %2."),
    ("WelcomePage", "%1 Support", "Support de %1", "Support d'%1"),
    ("Requirements",
     "<p>This computer does not satisfy the minimum requirements for installing %1.<br/>\n        Installation cannot continue.</p>",
     "<p>Cet ordinateur ne satisfait pas à la configuration minimale requise pour l'installation de %1.<br/>\n        L'installation ne peut pas continuer.",
     "<p>Cet ordinateur ne satisfait pas à la configuration minimale requise pour l'installation d'%1.<br/>\n        L'installation ne peut pas continuer.</p>"),
    # Fenêtre « À propos » : « 1 » parasite après chaque adresse, liens lisibles sur fond sombre
    ("AboutData", "Copyright %1-%2 %3 &lt;%4&gt;<br/>",
     "Copyright %1-%2 %3 &lt;%4&gt;1<br/>", "Copyright %1-%2 %3 &lt;%4&gt;<br/>"),
    ("AboutData",
     'Thanks to <a href="https://calamares.io/team/">the Calamares team</a> and the <a href="https://app.transifex.com/calamares/calamares/">Calamares translators team</a>.',
     'Merci à <a href="https://calamares.io/team/">l\'équipe de Calamares</a> et à <a href="https://app.transifex.com/calamares/calamares/">l\'équipe de traducteurs de Calamares</a>.',
     'Merci à <a style="color:#6FA4DC" href="https://calamares.io/team/">l\'équipe de Calamares</a> et à <a style="color:#6FA4DC" href="https://app.transifex.com/calamares/calamares/">l\'équipe de traducteurs de Calamares</a>.'),
    # Résumé : taille figée à « 1 Mio » au lieu de %1, entrées GPT prises pour un système de fichiers
    ("CreatePartitionJob", f"Create new {B}%1MiB{FB} partition on {B}%3{FB} (%2)",
     f"Créer une nouvelle partition de {B}1 Mio{FB} sur {B}%3{FB} (%2)",
     f"Créer une nouvelle partition de {B}%1 Mio{FB} sur {B}%3{FB} (%2)"),
    ("CreatePartitionJob", f"Create new {B}%1MiB{FB} partition on {B}%3{FB} (%2) with entries <em>%4</em>",
     f"Créer une nouvelle partition de {B}%1 Mio{FB} sur  {B}%3{FB} (%2) avec le système de fichier <em>%4</em>",
     f"Créer une nouvelle partition de {B}%1 Mio{FB} sur {B}%3{FB} (%2) avec les entrées <em>%4</em>"),
    ("FillGlobalStorageJob", f"Install %1 on {B}new{FB} %2 system partition",
     f"Installer %1 sur le {B}nouveau{FB} système de partition %2",
     f"Installer %1 sur la {B}nouvelle{FB} partition système %2"),
    # Chaînes sans traduction
    ("SetPartFlagsJob", f"Set flags on partition {B}%1{FB} to {B}%2{FB}", None,
     f"Configurer les drapeaux de la partition {B}%1{FB} sur {B}%2{FB}"),
    ("SetPartFlagsJob", f"Set flags on %1MiB {B}%2{FB} partition to {B}%3{FB}", None,
     f"Configurer les drapeaux de la partition {B}%2{FB} de %1 Mio sur {B}%3{FB}"),
    ("SetPartFlagsJob", f"Set flags on new partition to {B}%1{FB}", None,
     f"Configurer les drapeaux de la nouvelle partition sur {B}%1{FB}"),
    ("ChangeFilesystemLabelJob", f"Set filesystem label {B}%1{FB} to partition {B}%2{FB}", None,
     f"Donner l'étiquette {B}%1{FB} au système de fichiers de la partition {B}%2{FB}"),
    ("ChangeFilesystemLabelJob", f"Setting filesystem label {B}%1{FB} to partition {B}%2{FB}…", None,
     f"Ajout de l'étiquette {B}%1{FB} au système de fichiers de la partition {B}%2{FB}…"),
    ("TarballRunner", "Tarball extract file %1", None, "Extraction de l'archive %1"),
    ("UnpackFSCJob", "Unpack filesystems", None, "Décompresser les systèmes de fichiers"),
]

# Fautes dans des textes longs : (contexte, fragment d'origine, fragment corrigé), présent une seule fois
FRAGMENTS = [
    ("CreatePartitionTableJob", "Création d'une une nouvelle", "Création d'une nouvelle"),
    ("RemoveUserJob", "hors du du système", "hors du système"),
    ("PartitionViewStep", f"à côté{FB}d'un autre", f"à côté{FB} d'un autre"),
    # %1 vaut ici « Calamares », pas le nom du système (DebugWindow.cpp)
    ("WelcomePage", "À propos de l'installateur de %1", "À propos de l'installateur %1"),
    # Aide « ? » de la page Partitions
    ("DeviceInfoWidget", "est uniquement envisageable que sur", "n'est envisageable que sur"),
    ("DeviceInfoWidget", "<em>primaires</em>peuvent", "<em>primaires</em> peuvent"),
    ("DeviceInfoWidget", "acccessible", "accessible"),
    ("DeviceInfoWidget", "Cette installateur", "Cet installateur"),
]


def main():
    origine, depot = Path(sys.argv[1]), Path(sys.argv[2])
    lrelease = sys.argv[3] if len(sys.argv) > 3 else "lrelease"
    xml = origine.read_text(encoding="utf-8")
    blocs = re.split(r"(<context>.*?</context>)", xml, flags=re.S)
    for ctx, src, vieux, neuf in FIX:
        fait = 0
        for i, bloc in enumerate(blocs):
            if f"<name>{ctx}</name>" not in bloc:
                continue

            def remplace(m):
                nonlocal fait
                msg = m.group(0)
                if f"<source>{escape(src)}</source>" not in msg:
                    return msg
                avant = (f"<translation>{escape(vieux)}</translation>" if vieux is not None
                         else '<translation type="unfinished"/>')
                if msg.count(avant) != 1:
                    sys.exit(f"traduction inattendue : {ctx} | {src}\n{msg}")
                fait += 1
                return msg.replace(avant, f"<translation>{escape(neuf)}</translation>")

            blocs[i] = re.sub(r"<message[ >].*?</message>", remplace, bloc, flags=re.S)
        if fait != 1:
            sys.exit(f"{fait} chaîne(s) trouvée(s) au lieu d'une : {ctx} | {src}")
    for ctx, vieux, neuf in FRAGMENTS:
        fait = 0
        for i, bloc in enumerate(blocs):
            if f"<name>{ctx}</name>" in bloc:
                fait += bloc.count(escape(vieux))
                blocs[i] = bloc.replace(escape(vieux), escape(neuf))
        if fait != 1:
            sys.exit(f"{fait} fragment(s) trouvé(s) au lieu d'un : {ctx} | {vieux}")
    ts = depot / "tools/calamares/calamares_fr.ts"
    qm = depot / "packaging/emperor-config/tree/usr/share/calamares/lang/calamares_fr.qm"
    ts.write_text("".join(blocs), encoding="utf-8")
    qm.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([lrelease, str(ts), "-qm", str(qm)], check=True)
    print(f"{len(FIX) + len(FRAGMENTS)} corrections")


if __name__ == "__main__":
    main()
