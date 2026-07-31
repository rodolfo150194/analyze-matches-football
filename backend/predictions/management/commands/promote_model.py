"""
Comando Django para gestionar el pointer "live" de model_store.

Baseline (esta PR): --list / --version / --adopt-legacy.
El gate de comparacion obligatoria (--force/--reason contra compare_models)
llega en una PR posterior; hoy promote_model promueve directamente.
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

    def handle(self, *args, **options):
        if options['list']:
            self._list_versions()
            return

        if options['adopt_legacy']:
            self._adopt_legacy(options['adopt_legacy'])
            return

        if options['promote_version']:
            self._promote(options['promote_version'])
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

    def _promote(self, version):
        try:
            model_store.promote(version)
        except ModelStoreError as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(f'Promoted {version} to live.'))
