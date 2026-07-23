"""
Django signals for predictions app
Handles automatic bet settlement when matches finish
"""

from django.db.models.signals import post_save
from django.dispatch import receiver
from predictions.models import Match, Bet


@receiver(post_save, sender=Match)
def auto_settle_bets(sender, instance, **kwargs):
    """
    Auto-settle pending bets when a match finishes

    This signal is triggered after a Match is saved.
    If the match status is 'FINISHED', all pending bets for that match
    are automatically settled based on the match result.

    Args:
        sender: The Match model class
        instance: The Match instance that was saved
        **kwargs: Additional signal arguments
    """
    # Only process if match is finished
    if instance.status != 'FINISHED':
        return

    # Get all pending bets for this match
    pending_bets = Bet.objects.filter(
        match=instance,
        status='PENDING'
    )

    # Settle each bet
    settled_count = 0
    for bet in pending_bets:
        if bet.settle():
            settled_count += 1

    # Log the settlement
    if settled_count > 0:
        print(f"Auto-settled {settled_count} bet(s) for match: {instance}")
