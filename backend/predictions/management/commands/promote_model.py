"""
Comando Django para gestionar el pointer "live" de model_store.

--promote-version esta protegido por un gate hard-blocking: se rechaza la
promocion (CommandError) si la version no tiene una `comparison` registrada
(correr compare_models primero), si esa comparison quedo obsoleta (se
comparo contra una version que ya no es la live actual), o si su verdict es
FAIL/INCOMPARABLE. El unico override es `--force` junto con `--reason
"<texto>"` (ambos obligatorios a la vez, no uno u otro) -- la promocion
forzada queda registrada en current.json junto al verdict y el motivo.

El rollback no es un comando aparte: se corre `compare_models --candidate
<version-anterior> --live <version-actual>` y luego este mismo
`--promote-version <version-anterior>` -- si el veredicto da PASS, pasa por
el gate igual que cualquier otro candidato.
"""
from django.core.management.base import BaseCommand, CommandError

from predictions.ml import model_store
from predictions.ml.model_store import ModelStoreError


class Command(BaseCommand):
    help = 'Lista, promueve o adopta versiones de modelos ML (model_store)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--list', action='store_true',
            help='Lista las versiones almacenadas y cual esta live'
        )
        parser.add_argument(
            # NOTE: not "--version" -- Django's BaseCommand reserves that flag
            # (create_parser() adds its own `--version` action unconditionally,
            # so a command-defined one collides at parser-construction time).
            '--promote-version', type=str,
            help='Promueve esta version como live'
        )
        parser.add_argument(
            '--adopt-legacy', type=str, metavar='PATH',
            help='Registra un .pkl existente como version inicial promovida (sin reentrenar)'
        )
        parser.add_argument(
            '--force', action='store_true',
            help='Override deliberado del gate (requiere --reason)'
        )
        parser.add_argument(
            '--reason', type=str, metavar='TEXT',
            help='Motivo del override (requiere --force)'
        )

    def handle(self, *args, **options):
        if options['list']:
            self._list_versions()
            return

        if options['adopt_legacy']:
            self._adopt_legacy(options['adopt_legacy'])
            return

        if options['promote_version']:
            self._promote(options['promote_version'], options['force'], options['reason'])
            return

        raise CommandError('Especifica --list, --promote-version <id> o --adopt-legacy <path>')

    def _list_versions(self):
        versions = model_store.list_versions()
        if not versions:
            self.stdout.write(self.style.WARNING('No hay versiones de modelo almacenadas.'))
            return
        for meta in versions:
            marker = ' (live)' if meta.get('is_live') else ''
            source = meta.get('source', '?')
            self.stdout.write(f"{meta['version']}{marker}  source={source}")

    def _adopt_legacy(self, path):
        try:
            version = model_store.adopt_legacy(path)
        except ModelStoreError as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(
            f'Adopted legacy artifact as version {version} (now live).'
        ))

    def _promote(self, version, force, reason):
        if force and not reason:
            raise CommandError('--force requiere --reason "<motivo>"')
        if reason and not force:
            raise CommandError('--reason requiere --force')

        allowed, verdict, refuse_message = self._gate_status(version)
        if not allowed and not force:
            raise CommandError(refuse_message)

        try:
            if force:
                model_store.promote(version, forced=True, reason=reason, verdict=verdict)
            else:
                model_store.promote(version)
        except ModelStoreError as e:
            raise CommandError(str(e))

        if force:
            self.stdout.write(self.style.WARNING(
                f'FORCED promotion of {version} to live (verdict={verdict}): {reason}'
            ))
        else:
            self.stdout.write(self.style.SUCCESS(f'Promoted {version} to live.'))

    def _gate_status(self, version):
        """Returns (allowed, verdict, refuse_message). `allowed` is False
        when the version has no comparison, a stale one, or a FAIL/
        INCOMPARABLE verdict -- the only ways past that without --force."""
        try:
            meta = model_store.read_meta(version)
        except ModelStoreError as e:
            raise CommandError(str(e))

        comparison = meta.get('comparison')
        if not comparison:
            return False, None, (
                f"Version {version} has no recorded comparison. "
                f"Run 'manage.py compare_models --candidate {version}' first."
            )

        live = model_store.promoted_version()
        if comparison.get('against') != live:
            return False, comparison.get('verdict'), (
                f"Comparison for {version} is stale (compared against "
                f"{comparison.get('against')!r}, current live is {live!r}). "
                f"Re-run compare_models."
            )

        verdict = comparison.get('verdict')
        if verdict in ('FAIL', 'INCOMPARABLE'):
            return False, verdict, (
                f'Version {version} comparison against {live} is {verdict}. '
                f'Refusing promotion without --force --reason.'
            )

        return True, verdict, None
