"""
URL configuration for predictions app
"""

from django.urls import path
from django.views.generic import RedirectView
from django.http import JsonResponse
from . import views

app_name = 'predictions'

def health_check(request):
    """Simple health check endpoint for Docker/Dokploy"""
    from django.conf import settings
    import os

    return JsonResponse({
        'status': 'healthy',
        'debug': settings.DEBUG,
        'allowed_hosts': settings.ALLOWED_HOSTS,
        'host_header': request.get_host(),
        'env_allowed_hosts': os.getenv('ALLOWED_HOSTS', 'NOT_SET'),
    })

urlpatterns = [
    # Health check
    path('health/', health_check, name='health_check'),

    # Authentication
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path('logout/', views.logout_view, name='logout'),

    # Main pages
    path('', RedirectView.as_view(url='/login/', permanent=False), name='home'),
    path('matches/', views.matches_list, name='matches_list'),
    path('predictions/', views.predictions_view, name='predictions'),

    # Betting URLs — parked: analysis layer comes after the data base is rebuilt
    # path('bets/', views.BetListView.as_view(), name='bet_list'),
    # path('bets/add/', views.BetCreateManualView.as_view(), name='bet_create_manual'),
    # path('bets/<int:pk>/', views.BetDetailView.as_view(), name='bet_detail'),
    # path('bets/<int:pk>/edit/', views.BetUpdateView.as_view(), name='bet_update'),
    # path('bets/<int:pk>/delete/', views.BetDeleteView.as_view(), name='bet_delete'),
    # path('bets/<int:pk>/settle/', views.BetSettleView.as_view(), name='bet_settle'),
    # path('dashboard/', views.DashboardView.as_view(), name='dashboard'),
    # path('backtest/', views.BacktestView.as_view(), name='backtest'),

    # Odds Analysis API — parked (analyze_odds widget in predictions.html is a
    # plain fetch() call, not a {% url %} tag, so this is safe to disconnect)
    # path('api/analyze-odds/', views.analyze_odds_view, name='analyze_odds'),

    # LLM Analysis — parked
    # path('llm-analysis/', views.llm_analysis_view, name='llm_analysis'),
    # path('llm-analysis/<int:analysis_id>/', views.llm_analysis_detail, name='llm_analysis_detail'),
    # path('api/llm-analysis/run/', views.llm_analysis_run, name='llm_analysis_run'),
    # path('api/llm-analysis/save-bet/', views.save_llm_bet, name='save_llm_bet'),

]
