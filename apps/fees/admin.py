from django.contrib import admin

from .models import (
    Adjustment,
    Allocation,
    Concession,
    FeeItem,
    FeePlan,
    Invoice,
    InvoiceCounter,
    InvoiceLine,
    Payment,
    PaymentEvent,
    Receipt,
    ReceiptCounter,
    ReconciliationReport,
    Refund,
    StudentFeeAssignment,
    TaxConfig,
)


class NoDeleteAdminMixin:
    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FeePlan)
class FeePlanAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "course",
        "amount_paise",
        "frequency",
        "is_active",
        "effective_from",
        "effective_to",
    )
    list_filter = ("frequency", "is_active", "course")
    search_fields = ("name", "course__title")


@admin.register(FeeItem)
class FeeItemAdmin(admin.ModelAdmin):
    list_display = ("name", "amount_paise")
    search_fields = ("name",)


@admin.register(Concession)
class ConcessionAdmin(admin.ModelAdmin):
    list_display = ("student", "type", "value_type", "value", "valid_from", "valid_to")
    list_filter = ("type", "value_type")
    search_fields = ("student__full_name",)


@admin.register(TaxConfig)
class TaxConfigAdmin(admin.ModelAdmin):
    list_display = ("name", "rate_basis_points", "is_active")


@admin.register(StudentFeeAssignment)
class StudentFeeAssignmentAdmin(admin.ModelAdmin):
    list_display = ("student", "fee_plan", "start_date", "end_date", "status")
    list_filter = ("status", "fee_plan__frequency")
    search_fields = ("student__full_name",)


@admin.register(Invoice)
class InvoiceAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        "invoice_number",
        "student",
        "status",
        "issue_date",
        "due_date",
        "total_paise",
        "balance_paise",
    )
    list_filter = ("status", "issue_date")
    search_fields = ("invoice_number", "student__full_name")


@admin.register(InvoiceLine)
class InvoiceLineAdmin(admin.ModelAdmin):
    list_display = ("invoice", "description", "line_total_paise")


@admin.register(InvoiceCounter)
class InvoiceCounterAdmin(admin.ModelAdmin):
    list_display = ("financial_year", "last_value")


@admin.register(Adjustment)
class AdjustmentAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("invoice", "type", "amount_paise", "approved_by")
    list_filter = ("type",)


@admin.register(Payment)
class PaymentAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("id", "student", "amount_paise", "method", "status", "captured_at")
    list_filter = ("status", "method", "is_amount_mismatch")
    search_fields = ("razorpay_order_id", "razorpay_payment_id", "student__full_name")


@admin.register(PaymentEvent)
class PaymentEventAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("event_id", "source", "event_type", "received_at", "processed_at")
    list_filter = ("source", "event_type")


@admin.register(Allocation)
class AllocationAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("payment", "invoice", "amount_paise")


@admin.register(Receipt)
class ReceiptAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("receipt_number", "payment", "student", "amount_paise")
    readonly_fields = (
        "receipt_number",
        "payment",
        "student",
        "amount_paise",
        "pdf_file",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ReceiptCounter)
class ReceiptCounterAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("financial_year", "last_value")
    readonly_fields = ("financial_year", "last_value")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Refund)
class RefundAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("payment", "amount_paise", "idempotency_key", "created_by", "created_at")
    readonly_fields = (
        "payment",
        "amount_paise",
        "gateway_refund_id",
        "idempotency_key",
        "reason",
        "created_by",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False


@admin.register(ReconciliationReport)
class ReconciliationReportAdmin(NoDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        "report_date",
        "matched_count",
        "recorded_missed_count",
        "created_at",
    )
    readonly_fields = (
        "report_date",
        "matched_count",
        "missing_here",
        "missing_at_gateway",
        "amount_mismatches",
        "recorded_missed_count",
        "notes",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False
