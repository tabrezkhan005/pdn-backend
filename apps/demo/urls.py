from django.urls import path

from .views import DemoOutboxListView, SimulatePaymentView

urlpatterns = [
    path("outbox/", DemoOutboxListView.as_view(), name="demo-outbox"),
    path(
        "simulate-payment/",
        SimulatePaymentView.as_view(),
        name="demo-simulate-payment",
    ),
]
