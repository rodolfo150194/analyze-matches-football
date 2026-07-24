# Generated for apifootball-base-restructure PR1 (schema + backup).
#
# NOTE: `makemigrations` also detected pre-existing, unrelated model drift
# (Bet.closing_odds, a MatchOdds model) that was already present in
# models.py before this change and is NOT part of this migration/PR. That
# drift needs its own separate migration - see apply-progress risks.
#
# NOTE (fix pass, PR1 verify-report WARNING-1): ApiFootballSyncState uses a
# tri-state `status` CharField (not_started/in_progress/completed/
# halted_budget) instead of the original boolean `done`. This migration was
# never applied to the real dev DB, so it was regenerated in place rather
# than adding a follow-up migration.

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('predictions', '0011_match_best_players_match_momentum_graph_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='match',
            name='sofascore_event_id',
            field=models.IntegerField(blank=True, db_index=True, null=True, unique=True),
        ),
        migrations.AddField(
            model_name='match',
            name='stats_synced_at',
            field=models.DateTimeField(blank=True, help_text='Timestamp cuando las estadisticas detalladas (stats/eventos/lineups) fueron sincronizadas exitosamente', null=True),
        ),
        migrations.AddField(
            model_name='team',
            name='sofascore_id',
            field=models.IntegerField(blank=True, db_index=True, null=True, unique=True),
        ),
        migrations.CreateModel(
            name='ApiFootballSyncState',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('season', models.IntegerField(db_index=True)),
                ('phase', models.CharField(choices=[('fixtures', 'Fixtures'), ('detail', 'Detail')], max_length=20)),
                ('last_fixture_id', models.IntegerField(blank=True, null=True)),
                ('total_fixtures', models.IntegerField(blank=True, null=True)),
                ('processed_fixtures', models.IntegerField(default=0)),
                ('coverage_ok', models.BooleanField(default=True)),
                ('status', models.CharField(choices=[('not_started', 'Not Started'), ('in_progress', 'In Progress'), ('completed', 'Completed'), ('halted_budget', 'Halted (Budget Exhausted)')], db_index=True, default='not_started', max_length=20)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('competition', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sync_states', to='predictions.competition')),
            ],
            options={
                'verbose_name': 'API-Football Sync State',
                'verbose_name_plural': 'API-Football Sync States',
                'db_table': 'apifootball_sync_state',
                'indexes': [models.Index(fields=['status'], name='apifootball_status_fb101b_idx')],
                'unique_together': {('competition', 'season', 'phase')},
            },
        ),
    ]
