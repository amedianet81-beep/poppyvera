from django.contrib import admin
from .models import ItemCategory, UnitOfMeasure


@admin.register(ItemCategory)
class ItemCategoryAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "business",
        "is_active",
        "created_at",
    )
    list_filter = ("is_active", "business")
    search_fields = ("name", "business__name")
    ordering = ("name",)


@admin.register(UnitOfMeasure)
class UnitOfMeasureAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "abbreviation",
        "business",
        "decimal_places",
        "is_active",
    )
    list_filter = ("is_active", "business")
    search_fields = ("name", "abbreviation", "business__name")
    ordering = ("name",)