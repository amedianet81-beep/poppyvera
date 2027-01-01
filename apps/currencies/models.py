
from django.db import models


class Currency(models.Model):
    code = models.CharField(max_length=3, primary_key=True)
    name = models.CharField(max_length=100)
    symbol = models.CharField(max_length=10, blank=True, default="")
    decimal_places = models.PositiveSmallIntegerField(default=2)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class BusinessCurrency(models.Model):
    business = models.ForeignKey(
        "businesses.Business",
        on_delete=models.PROTECT,
        related_name="business_currencies"
    )
    currency = models.ForeignKey(
        Currency,
        on_delete=models.PROTECT,
        related_name="businesses"
    )
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "currency"],
                name="unique_business_currency"
            ),
            models.UniqueConstraint(
                fields=["business"],
                condition=models.Q(is_default=True),
                name="unique_default_currency_per_business"
            )
        ]

    def __str__(self):
        return f"{self.business.name} - {self.currency.code}"

class ExchangeRate(models.Model):
    business = models.ForeignKey(
        "businesses.Business",
        on_delete=models.PROTECT,
        related_name="exchange_rates"
    )
    from_currency = models.ForeignKey(
        Currency,
        on_delete=models.PROTECT,
        related_name="exchange_rates_from"
    )
    to_currency = models.ForeignKey(
        Currency,
        on_delete=models.PROTECT,
        related_name="exchange_rates_to"
    )
    rate = models.DecimalField(max_digits=24, decimal_places=10)
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_at"]
        indexes = [
            models.Index(
                fields=["business", "from_currency", "to_currency", "-effective_at"],
                name="exchange_rate_lookup_idx"
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rate__gt=0),
                name="exchange_rate_positive"
            )
        ]

    def __str__(self):
        return f"{self.from_currency_id}/{self.to_currency_id}: {self.rate}"
