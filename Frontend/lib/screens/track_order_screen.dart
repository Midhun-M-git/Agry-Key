import 'package:flutter/material.dart';
import '../services/payment_service.dart';
import '../utils/localization.dart';
import 'invoice_screen.dart';

class TrackOrderScreen extends StatefulWidget {
  final int? orderId;
  const TrackOrderScreen({super.key, this.orderId});

  @override
  State<TrackOrderScreen> createState() => _TrackOrderScreenState();
}

class _TrackOrderScreenState extends State<TrackOrderScreen> {
  final PaymentService _paymentService = const PaymentService();
  bool _isLoading = true;
  Map<String, dynamic>? _order;
  String? _errorMessage;
  int? _effectiveId;

  @override
  void initState() {
    super.initState();
    _effectiveId = widget.orderId;
    if (_effectiveId == null || _effectiveId! <= 0) {
      _isLoading = false;
      _errorMessage = 'Open order tracking from a real order in My Orders.';
    } else {
      _fetchOrder();
    }
  }

  Future<void> _fetchOrder() async {
    final orderId = _effectiveId;
    if (orderId == null || orderId <= 0) return;
    setState(() => _isLoading = true);
    try {
      final res = await _paymentService.getOrder(orderId);
      if (mounted) {
        setState(() {
          _order = res;
          _isLoading = false;
          _errorMessage = null;
        });
        return;
      }
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _order = null;
        _errorMessage = error.toString().replaceFirst('Exception: ', '');
        _isLoading = false;
      });
    }
  }

  Widget _stepTile(
      {required String title,
      required String subtitle,
      required bool isDone,
      required bool isCurrent}) {
    Color color = isDone
        ? Colors.green
        : (isCurrent ? Colors.orange : Colors.grey.shade400);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Column(
          children: [
            CircleAvatar(
              radius: 12,
              backgroundColor: color,
              child: Icon(
                isDone
                    ? Icons.check
                    : (isCurrent ? Icons.refresh : Icons.circle),
                size: 14,
                color: Colors.white,
              ),
            ),
            Container(
                width: 2,
                height: 36,
                color: isDone ? Colors.green : Colors.grey.shade300),
          ],
        ),
        const SizedBox(width: 14),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title,
                  style: TextStyle(
                      fontWeight: FontWeight.bold,
                      color:
                          isCurrent ? Colors.orange.shade900 : Colors.black87)),
              Text(subtitle,
                  style: const TextStyle(fontSize: 12, color: Colors.black54)),
              const SizedBox(height: 18),
            ],
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final status = (_order?["status"] ?? "UNKNOWN").toString().toUpperCase();
    final isConfirmed =
        status == "CONFIRMED" || status == "SHIPPED" || status == "DELIVERED";
    final isShipped = status == "SHIPPED" || status == "DELIVERED";
    final isDelivered = status == "DELIVERED";

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
        title: Text(L10n.get("Track Order", "ഓർഡർ ട്രാക്ക് ചെയ്യുക",
            "ऑर्डर ट्रैक करें", "ஆர்டரை கண்காணிக்கவும்")),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _fetchOrder),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator())
          : _order == null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.local_shipping_outlined,
                            size: 48, color: Colors.green),
                        const SizedBox(height: 12),
                        Text(_errorMessage ?? 'Order details are unavailable.',
                            textAlign: TextAlign.center),
                        const SizedBox(height: 12),
                        if (_effectiveId != null)
                          OutlinedButton.icon(
                            onPressed: _fetchOrder,
                            icon: const Icon(Icons.refresh),
                            label: const Text('Try again'),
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
                      Card(
                        elevation: 3,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12)),
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                mainAxisAlignment:
                                    MainAxisAlignment.spaceBetween,
                                children: [
                                  Text(
                                    "Order #${_order?["id"] ?? _effectiveId}",
                                    style: const TextStyle(
                                        fontWeight: FontWeight.bold,
                                        fontSize: 16),
                                  ),
                                  Container(
                                    padding: const EdgeInsets.symmetric(
                                        horizontal: 10, vertical: 4),
                                    decoration: BoxDecoration(
                                      color: Colors.green.shade50,
                                      borderRadius: BorderRadius.circular(20),
                                      border: Border.all(color: Colors.green),
                                    ),
                                    child: Text(status,
                                        style: TextStyle(
                                            color: Colors.green.shade800,
                                            fontWeight: FontWeight.bold,
                                            fontSize: 12)),
                                  ),
                                ],
                              ),
                              const Divider(height: 20),
                              Text(
                                "${_order?["product_name"] ?? "Produce"}",
                                style: const TextStyle(
                                    fontSize: 18, fontWeight: FontWeight.bold),
                              ),
                              const SizedBox(height: 4),
                              Text(
                                  "Quantity: ${_order?["quantity"]} ${_order?["unit"] ?? "kg"} • Total: ₹${_order?["total_amount"]}"),
                              const SizedBox(height: 4),
                              Text(
                                  "Farmer: ${_order?["farmer_name"] ?? "Registered Producer"}",
                                  style:
                                      const TextStyle(color: Colors.black54)),
                              Text(
                                  "Address: ${_order?["delivery_address"] ?? "On file"}",
                                  style:
                                      const TextStyle(color: Colors.black54)),
                            ],
                          ),
                        ),
                      ),
                      const SizedBox(height: 20),
                      Card(
                        elevation: 3,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12)),
                        child: Padding(
                          padding: const EdgeInsets.all(16),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text("Order status",
                                  style: TextStyle(
                                      fontWeight: FontWeight.bold,
                                      fontSize: 16)),
                              const SizedBox(height: 16),
                              _stepTile(
                                title: "Order Placed & Registered",
                                subtitle: "Order record created by the server",
                                isDone: status != "UNKNOWN",
                                isCurrent: status == "PENDING",
                              ),
                              _stepTile(
                                title: "Confirmed by Farmer",
                                subtitle: "Waiting for a server status update",
                                isDone: isConfirmed,
                                isCurrent: status == "CONFIRMED",
                              ),
                              _stepTile(
                                title: "Produce In Transit",
                                subtitle: "Waiting for a server status update",
                                isDone: isShipped,
                                isCurrent: status == "SHIPPED",
                              ),
                              _stepTile(
                                title: "Delivered & Verified",
                                subtitle: "Waiting for a server status update",
                                isDone: isDelivered,
                                isCurrent: status == "DELIVERED",
                              ),
                            ],
                          ),
                        ),
                      ),
                      const SizedBox(height: 20),
                      SizedBox(
                        width: double.infinity,
                        child: ElevatedButton.icon(
                          onPressed: () {
                            Navigator.push(
                              context,
                              MaterialPageRoute(
                                builder: (_) => InvoiceScreen(
                                    orderId:
                                        _order?["id"] as int? ?? _effectiveId!),
                              ),
                            );
                          },
                          icon: const Icon(Icons.receipt_long),
                          label: const Text("View & Download Tax Invoice PDF"),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: Colors.green.shade700,
                            foregroundColor: Colors.white,
                            padding: const EdgeInsets.symmetric(vertical: 14),
                            shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(10)),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
    );
  }
}
