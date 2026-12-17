import 'package:flutter/material.dart';
import '../services/payment_service.dart';
import '../services/razorpay_checkout.dart';
import '../utils/localization.dart';
import 'invoice_screen.dart';
import 'order_tracking_screen.dart';

class PaymentScreen extends StatefulWidget {
  final int? orderId;
  final double? totalAmount;
  final String? productName;
  final double? quantity;
  final String? unit;
  final String? deliveryAddress;
  final PaymentService? paymentService;
  final RazorpayCheckout? razorpayCheckout;

  const PaymentScreen({
    super.key,
    this.orderId,
    this.totalAmount,
    this.productName,
    this.quantity,
    this.unit,
    this.deliveryAddress,
    this.paymentService,
    this.razorpayCheckout,
  });

  @override
  State<PaymentScreen> createState() => _PaymentScreenState();
}

class _PaymentScreenState extends State<PaymentScreen> {
  static const String _invalidPaymentAmountMessage =
      "The payment amount returned by the server is invalid or too small for online checkout. "
      "Please refresh the order, choose Cash on Delivery, or contact support.";

  late final PaymentService _paymentService;
  late final RazorpayCheckout _razorpayCheckout;

  String selectedPayment = "COD";
  bool _isProcessing = false;
  bool _isVerifyingPayment = false;
  bool _paymentVerificationBlocked = false;
  String? _errorMessage;
  String? _checkoutMessage;
  Map<String, dynamic>? _paymentSuccessData;
  String? _activeRazorpayOrderId;
  RazorpayPaymentResult? _pendingRazorpayPayment;

  late int _effectiveOrderId;
  late double _effectiveTotal;
  late String _effectiveProduct;
  late double _effectiveQty;
  late String _effectiveUnit;

  bool get _hasExplicitOrder => widget.orderId != null || widget.totalAmount != null;

  bool get _canSelectPaymentMethod =>
      !_isProcessing &&
      _pendingRazorpayPayment == null &&
      !_paymentVerificationBlocked &&
      _paymentSuccessData == null;

  void _handlePaymentMethodChanged(String? value) {
    if (!_canSelectPaymentMethod || value == null || value == selectedPayment) {
      return;
    }
    setState(() => selectedPayment = value);
  }

  @override
  void initState() {
    super.initState();
    _paymentService = widget.paymentService ?? const PaymentService();
    _razorpayCheckout = widget.razorpayCheckout ?? RazorpayFlutterCheckout();
    _effectiveOrderId = widget.orderId ?? 0;
    _effectiveTotal = widget.totalAmount ?? 0.0;
    _effectiveProduct = widget.productName ?? "Farm Produce";
    _effectiveQty = widget.quantity ?? 1.0;
    _effectiveUnit = widget.unit ?? "Kg";
  }

  @override
  void dispose() {
    _razorpayCheckout.clear();
    super.dispose();
  }

  Future<void> _processPayment() async {
    if (_isProcessing || _paymentSuccessData != null || _paymentVerificationBlocked) {
      return;
    }

    // A successful Razorpay callback must be retried against the server rather
    // than opening another checkout and risking a second charge.
    if (_pendingRazorpayPayment != null) {
      await _verifyPendingPayment();
      return;
    }

    setState(() {
      _isProcessing = true;
      _isVerifyingPayment = false;
      _errorMessage = null;
      _checkoutMessage = null;
    });

    try {
      if (selectedPayment == "COD") {
        final codResult = await _paymentService.confirmCodPayment(_effectiveOrderId);
        if (!mounted) return;
        setState(() {
          _isProcessing = false;
          _paymentSuccessData = {
            "status": "CONFIRMED",
            "method": "Cash on Delivery",
            "order_id": _effectiveOrderId,
            "payment_id": codResult["id"] ?? codResult["payment_id"],
          };
        });
        return;
      }

      if (_effectiveOrderId <= 0) {
        throw Exception(
          "This order could not be verified. Please return to your order and try again.",
        );
      }

      // The backend creates the gateway order from its authoritative order
      // total and stores the associated payment record before checkout opens.
      final gatewayOrder = await _paymentService.createPaymentOrder(_effectiveOrderId);
      if (!mounted) return;

      final responseOrderId = gatewayOrder["order_id"];
      if (responseOrderId is! num || responseOrderId.toInt() != _effectiveOrderId) {
        throw Exception("The payment session did not match this order. Please try again.");
      }

      final razorpayOrderId =
          (gatewayOrder["razorpay_order_id"] as String? ?? "").trim();
      final razorpayKeyId =
          (gatewayOrder["razorpay_key_id"] as String? ?? "").trim();
      if (razorpayOrderId.isEmpty ||
          razorpayOrderId.startsWith("order_mock_") ||
          razorpayKeyId.isEmpty ||
          razorpayKeyId.toLowerCase().contains("placeholder")) {
        setState(() {
          _isProcessing = false;
          _errorMessage =
              "Online payment is not configured. Please use Cash on Delivery or contact support.";
        });
        return;
      }

      final amount = (gatewayOrder["amount"] as num?)?.toDouble();
      if (amount == null || !amount.isFinite || amount <= 0) {
        throw Exception(_invalidPaymentAmountMessage);
      }
      final amountInPaise = (amount * 100).round();
      if (amountInPaise <= 0) {
        throw Exception(_invalidPaymentAmountMessage);
      }
      final currency =
          (gatewayOrder["currency"] as String? ?? "INR").trim().toUpperCase();
      if (currency.isEmpty) {
        throw Exception("The server did not provide a payment currency.");
      }

      setState(() {
        // Keep the displayed total aligned with the amount returned by the
        // backend, which is also the amount used by the Razorpay order.
        _effectiveTotal = amount;
      });
      _activeRazorpayOrderId = razorpayOrderId;
      _razorpayCheckout.open(
        options: {
          "key": razorpayKeyId,
          "order_id": razorpayOrderId,
          "amount": amountInPaise,
          "currency": currency,
          "name": "AgriKey",
          "description": "$_effectiveProduct - Order #$_effectiveOrderId",
          "theme": {"color": "#2E7D32"},
        },
        onSuccess: _handleRazorpaySuccess,
        onFailure: _handleRazorpayFailure,
        onExternalWallet: _handleExternalWallet,
      );
    } catch (e) {
      if (!mounted) return;
      _activeRazorpayOrderId = null;
      setState(() {
        _isProcessing = false;
        _isVerifyingPayment = false;
        _errorMessage = _exceptionMessage(e);
      });
    }
  }

  Future<void> _handleRazorpaySuccess(RazorpayPaymentResult result) async {
    if (!mounted ||
        _pendingRazorpayPayment != null ||
        _paymentSuccessData != null) {
      return;
    }

    final expectedOrderId = _activeRazorpayOrderId;
    if (expectedOrderId == null || expectedOrderId.isEmpty) {
      setState(() {
        _isProcessing = false;
        _isVerifyingPayment = false;
        _paymentVerificationBlocked = true;
        _errorMessage =
            "Razorpay reported a payment, but its order reference is unavailable. "
            "Do not pay again; contact support.";
      });
      return;
    }

    final callbackOrderId = result.orderId?.trim();
    _pendingRazorpayPayment = result;
    if (callbackOrderId == null ||
        callbackOrderId.isEmpty ||
        callbackOrderId != expectedOrderId) {
      setState(() {
        _isProcessing = false;
        _isVerifyingPayment = false;
        _paymentVerificationBlocked = true;
        _errorMessage =
            "Razorpay returned an incomplete or different order reference. "
            "Do not pay again; contact support.";
      });
      return;
    }

    await _verifyPendingPayment();
  }

  Future<void> _verifyPendingPayment() async {
    final payment = _pendingRazorpayPayment;
    final razorpayOrderId = _activeRazorpayOrderId;
    final paymentId = payment?.paymentId?.trim();
    final signature = payment?.signature?.trim();

    if (payment == null ||
        razorpayOrderId == null ||
        razorpayOrderId.isEmpty ||
        paymentId == null ||
        paymentId.isEmpty ||
        signature == null ||
        signature.isEmpty) {
      if (!mounted) return;
      setState(() {
        _isProcessing = false;
        _isVerifyingPayment = false;
        _paymentVerificationBlocked = true;
        _errorMessage =
            "Razorpay reported a payment, but the verification details are incomplete. "
            "Do not pay again; contact support.";
      });
      return;
    }

    setState(() {
      _isProcessing = true;
      _isVerifyingPayment = true;
      _errorMessage = null;
      _checkoutMessage = null;
    });

    try {
      final verification = await _paymentService.verifyPayment(
        razorpayOrderId: razorpayOrderId,
        razorpayPaymentId: paymentId,
        razorpaySignature: signature,
      );
      if (!mounted) return;

      final verifiedOrderId = verification["order_id"];
      final isVerified =
          (verification["status"] as String?)?.toUpperCase() == "SUCCESS" &&
          (verification["order_status"] as String?)?.toUpperCase() ==
              "CONFIRMED" &&
          verifiedOrderId is num &&
          verifiedOrderId.toInt() == _effectiveOrderId;
      if (!isVerified) {
        throw Exception("The server did not confirm payment for this order.");
      }

      setState(() {
        _isProcessing = false;
        _isVerifyingPayment = false;
        _paymentSuccessData = {
          "status": "CONFIRMED",
          "method": "Razorpay",
          "order_id": _effectiveOrderId,
          "payment_id": paymentId,
        };
        _activeRazorpayOrderId = null;
        _pendingRazorpayPayment = null;
        _paymentVerificationBlocked = false;
      });
    } catch (e) {
      if (!mounted) return;
      final detail = _exceptionMessage(e);
      const message =
          "Razorpay reported a successful payment, but server confirmation is pending. "
          "Do not pay again; retry verification or contact support.";
      setState(() {
        _isProcessing = false;
        _isVerifyingPayment = false;
        _errorMessage = detail.isEmpty ? message : "$message $detail";
      });
    }
  }

  void _handleRazorpayFailure(RazorpayPaymentFailure failure) {
    if (!mounted ||
        _pendingRazorpayPayment != null ||
        _paymentSuccessData != null) {
      return;
    }

    final detail = failure.message?.trim();
    final detailText = detail == null || detail.isEmpty ? "" : " $detail";
    setState(() {
      _isProcessing = false;
      _isVerifyingPayment = false;
      _activeRazorpayOrderId = null;
      _checkoutMessage = null;
      _errorMessage = failure.isCancelled
          ? "Payment was cancelled before confirmation. "
              "You can try again or choose Cash on Delivery."
          : "Razorpay could not complete the payment.$detailText "
              "Please retry or choose Cash on Delivery.";
    });
  }

  void _handleExternalWallet(String? walletName) {
    if (!mounted || _pendingRazorpayPayment != null) return;
    final wallet = walletName?.trim();
    setState(() {
      _checkoutMessage = wallet == null || wallet.isEmpty
          ? "Complete payment in your external wallet, then return to Razorpay checkout."
          : "Complete payment in $wallet, then return to Razorpay checkout.";
    });
  }

  String _exceptionMessage(Object error) =>
      error.toString().replaceFirst("Exception: ", "").trim();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF7FAF7),
      appBar: AppBar(
        title: Text(
          L10n.get(
            "Secure Checkout & Payment",
            "സുരക്ഷിത പേയ്‌മെന്റ്",
            "सुरक्षित भुगतान",
            "பாதுகாப்பான கட்டணம்",
          ),
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
      ),
      body: !_hasExplicitOrder
          ? Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Icon(Icons.shopping_bag_outlined, size: 72, color: Colors.grey.shade400),
                    const SizedBox(height: 16),
                    Text(
                      L10n.get(
                        "No Active Order to Pay",
                        "പേയ്‌മെന്റിന് ഓർഡറുകൾ ഒന്നും ഇല്ല",
                        "भुगतान के लिए कोई सक्रिय ऑर्डर नहीं",
                        "செலுத்த எந்த செயலில் உள்ள ஆர்டரும் இல்லை",
                      ),
                      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      L10n.get(
                        "Please select a product from the marketplace and place an order first.",
                        "മാർക്കറ്റിൽ നിന്ന് ഒരു ഉൽപ്പന്നം തിരഞ്ഞെടുത്ത് ഓർഡർ ചെയ്യുക.",
                        "कृपया पहले बाज़ार से कोई उत्पाद चुनें और ऑर्डर दें।",
                        "தயவுசெய்து சந்தையிலிருந்து ஒரு பொருளைத் தேர்ந்தெடுத்து முதலில் ஆர்டர் செய்யுங்கள்.",
                      ),
                      textAlign: TextAlign.center,
                      style: TextStyle(color: Colors.grey.shade600),
                    ),
                    const SizedBox(height: 24),
                    ElevatedButton.icon(
                      onPressed: () => Navigator.pop(context),
                      icon: const Icon(Icons.arrow_back),
                      label: Text(
                        L10n.get(
                          "Back to Marketplace",
                          "മാർക്കറ്റിലേക്ക് മടങ്ങുക",
                          "वापस बाज़ार जाएं",
                          "மீண்டும் சந்தைக்கு செல்லவும்",
                        ),
                      ),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: Colors.green,
                        foregroundColor: Colors.white,
                        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
                      ),
                    ),
                  ],
                ),
              ),
            )
          : SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
            // Order Summary Card
            Card(
              elevation: 2,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          L10n.get(
                            "Order Summary",
                            "ഓർഡർ വിവരങ്ങൾ",
                            "ऑर्डर सारांश",
                            "ஆர்டர் சுருக்கம்",
                          ),
                          style: const TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                          decoration: BoxDecoration(
                            color: Colors.green.shade50,
                            borderRadius: BorderRadius.circular(6),
                            border: Border.all(color: Colors.green.shade300),
                          ),
                          child: Text(
                            "Order #$_effectiveOrderId",
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.bold,
                              color: Colors.green.shade800,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const Divider(height: 20),
                    _summaryRow("Produce Item", _effectiveProduct),
                    _summaryRow("Quantity", "$_effectiveQty $_effectiveUnit"),
                    if (widget.deliveryAddress != null && widget.deliveryAddress!.isNotEmpty)
                      _summaryRow("Delivery Address", widget.deliveryAddress!),
                    const Divider(height: 20),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text(
                          "Total Payable Amount",
                          style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                        ),
                        Text(
                          "INR ${_effectiveTotal.toStringAsFixed(2)}",
                          style: TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.bold,
                            color: Colors.green.shade900,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),

            const SizedBox(height: 20),

            if (_paymentSuccessData != null) ...[
              _buildSuccessState(),
            ] else ...[
              Text(
                L10n.get(
                  "Select Payment Gateway Method",
                  "പേയ്‌മെന്റ് രീതി തിരഞ്ഞെടുക്കുക",
                  "भुगतान विधि चुनें",
                  "கட்டண முறையைத் தேர்ந்தெடுக்கவும்",
                ),
                style: const TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 10),

              RadioGroup<String>(
                groupValue: selectedPayment,
                onChanged: _handlePaymentMethodChanged,
                child: Column(
                  children: [
                    _paymentOptionTile(
                      value: "RAZORPAY",
                      title: "Razorpay Online Payment",
                      subtitle:
                          "Choose UPI, card, net banking or an available "
                          "wallet in secure checkout.",
                      icon: Icons.account_balance_wallet,
                    ),
                    _paymentOptionTile(
                      value: "COD",
                      title: "Cash On Delivery / Farmgate Settlement",
                      subtitle: "Pay farmer directly upon verified receipt of produce",
                      icon: Icons.local_shipping,
                    ),
                  ],
                ),
              ),

              if (_errorMessage != null) ...[
                const SizedBox(height: 16),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: Colors.red.shade50,
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: Colors.red.shade200),
                  ),
                  child: Row(
                    children: [
                      const Icon(Icons.error_outline, color: Colors.red),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _errorMessage!,
                          style: const TextStyle(color: Colors.red),
                        ),
                      ),
                    ],
                  ),
                ),
              ],

              if (_checkoutMessage != null) ...[
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: Colors.blue.shade50,
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: Colors.blue.shade200),
                  ),
                  child: Row(
                    children: [
                      Icon(Icons.info_outline, color: Colors.blue.shade800),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _checkoutMessage!,
                          style: TextStyle(color: Colors.blue.shade900),
                        ),
                      ),
                    ],
                  ),
                ),
              ],

              const SizedBox(height: 24),

              SizedBox(
                width: double.infinity,
                height: 52,
                child: ElevatedButton.icon(
                  onPressed: _isProcessing || _paymentVerificationBlocked
                      ? null
                      : _processPayment,
                  icon: _isProcessing
                      ? const SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(
                            color: Colors.white,
                            strokeWidth: 2,
                          ),
                        )
                      : const Icon(Icons.lock),
                  label: Text(
                    _isProcessing
                        ? _isVerifyingPayment
                            ? "Verifying Payment..."
                            : selectedPayment == "COD"
                                ? "Confirming Order..."
                                : "Opening Razorpay..."
                        : _paymentVerificationBlocked
                            ? "Contact Support for Payment Help"
                            : _pendingRazorpayPayment != null
                                ? "Retry Payment Verification"
                                : selectedPayment == "COD"
                                    ? "Confirm Cash On Delivery "
                                        "(INR ${_effectiveTotal.toStringAsFixed(2)})"
                                    : "Pay INR ${_effectiveTotal.toStringAsFixed(2)}",
                    style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                  ),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: Colors.green.shade700,
                    foregroundColor: Colors.white,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(10),
                    ),
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildSuccessState() {
    final isCod = _paymentSuccessData!["method"] == "Cash on Delivery";
    return Card(
      elevation: 3,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          children: [
            Icon(Icons.check_circle, color: Colors.green.shade700, size: 64),
            const SizedBox(height: 12),
            Text(
              isCod ? "Cash on Delivery Order Confirmed" : "Payment Confirmed Successfully",
              style: TextStyle(fontSize: 19, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            Text(
              isCod
                  ? "Order #$_effectiveOrderId is confirmed. Payment is due when the produce is delivered."
                  : "Order #$_effectiveOrderId has been recorded and confirmed on the system.",
              textAlign: TextAlign.center,
              style: const TextStyle(color: Colors.grey, fontSize: 13),
            ),
            const Divider(height: 28),
            if (_paymentSuccessData!["payment_id"] != null)
              _summaryRow("Payment Reference", "${_paymentSuccessData!["payment_id"]}"),
            _summaryRow("Order Status", "CONFIRMED"),
            if (isCod) _summaryRow("Payment Status", "PAYMENT DUE ON DELIVERY"),
            const SizedBox(height: 24),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () {
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => InvoiceScreen(orderId: _effectiveOrderId),
                        ),
                      );
                    },
                    icon: const Icon(Icons.receipt),
                    label: const Text("View Invoice"),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: ElevatedButton.icon(
                    onPressed: () {
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const OrderTrackingScreen(),
                        ),
                      );
                    },
                    icon: const Icon(Icons.local_shipping),
                    label: const Text("Track Order"),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: Colors.green.shade700,
                      foregroundColor: Colors.white,
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _paymentOptionTile({
    required String value,
    required String title,
    required String subtitle,
    required IconData icon,
  }) {
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      elevation: selectedPayment == value ? 2 : 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: BorderSide(
          color: selectedPayment == value ? Colors.green : Colors.grey.shade300,
          width: selectedPayment == value ? 1.5 : 1,
        ),
      ),
      child: RadioListTile<String>(
        value: value,
        selected: selectedPayment == value,
        enabled: _canSelectPaymentMethod,
        activeColor: Colors.green.shade800,
        secondary: Icon(icon, color: Colors.green.shade800),
        title: Text(title, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
        subtitle: Text(subtitle, style: const TextStyle(fontSize: 12, color: Colors.grey)),
      ),
    );
  }

  Widget _summaryRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: const TextStyle(color: Colors.black54, fontSize: 13)),
          Text(value, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
        ],
      ),
    );
  }
}
