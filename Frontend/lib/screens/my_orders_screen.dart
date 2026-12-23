import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../services/orders_service.dart';
import '../utils/localization.dart';
import 'invoice_screen.dart';
import 'track_order_screen.dart';

class MyOrdersScreen extends ConsumerStatefulWidget {
  final bool isFarmerView;

  const MyOrdersScreen({super.key, this.isFarmerView = false});

  @override
  ConsumerState<MyOrdersScreen> createState() => _MyOrdersScreenState();
}

class _MyOrdersScreenState extends ConsumerState<MyOrdersScreen> {
  List<OrderModel> _orders = [];
  Set<int> _reviewedOrderIds = {};
  bool _isLoading = true;

  @override
  void initState() {
    super.initState();
    _loadOrders();
  }

  Future<void> _loadOrders() async {
    setState(() => _isLoading = true);
    final ordersFuture = OrdersService.getOrders();
    final reviewedFuture = widget.isFarmerView
        ? Future.value(<int>{})
        : OrdersService.getReviewedOrderIds();
    final orders = await ordersFuture;
    final reviewed = await reviewedFuture;
    if (mounted) {
      setState(() {
        _orders = orders;
        _reviewedOrderIds = reviewed;
        _isLoading = false;
      });
    }
  }

  Future<void> _openReviewSheet(OrderModel order) async {
    final submitted = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (_) => _ReviewOrderSheet(order: order),
    );

    if (submitted == true && mounted) {
      setState(() => _reviewedOrderIds.add(order.id));
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            L10n.get(
              "Thank you! Your verified review has been saved.",
              "നന്ദി! നിങ്ങളുടെ അഭിപ്രായം രേഖപ്പെടുത്തി.",
              "धन्यवाद! आपकी सत्यापित समीक्षा सहेजी गई है।",
              "நன்றி! உங்கள் சரிபார்க்கப்பட்ட மதிப்பாய்வு சேமிக்கப்பட்டது.",
            ),
          ),
          backgroundColor: Colors.green,
        ),
      );
    }
  }

  Color _getStatusColor(String status) {
    switch (status.toUpperCase()) {
      case 'DELIVERED':
        return Colors.green;
      case 'SHIPPED':
        return Colors.blue;
      case 'CONFIRMED':
        return Colors.teal;
      case 'CANCELLED':
        return Colors.red;
      case 'PENDING':
      default:
        return Colors.orange;
    }
  }

  Future<void> _updateOrderStatus(OrderModel order, String nextStatus) async {
    final updated = await OrdersService.updateStatus(order.id, nextStatus);
    if (updated != null && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text("Order #${order.id} status updated to $nextStatus"),
          backgroundColor: Colors.green,
        ),
      );
      _loadOrders();
    } else if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text("Failed to update status. Transition may not be allowed."),
          backgroundColor: Colors.red,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF163F26),
        foregroundColor: Colors.white,
        title: Text(
          widget.isFarmerView
              ? L10n.get("Incoming Orders", "ലഭിച്ച ഓർഡറുകൾ", "आने वाले ऑर्डर", "வந்த ஆர்டர்கள்")
              : L10n.get("My Orders", "എന്റെ ഓർഡറുകൾ", "मेरे ऑर्डर", "என் ஆர்டர்கள்"),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _loadOrders,
          ),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _loadOrders,
              child: _orders.isEmpty
                  ? ListView(
                      physics: const AlwaysScrollableScrollPhysics(),
                      children: [
                        SizedBox(height: MediaQuery.of(context).size.height * 0.28),
                        Center(
                          child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Icon(Icons.inventory_2_outlined, size: 64, color: Colors.grey.shade400),
                              const SizedBox(height: 16),
                              Text(
                                L10n.get(
                                  "No orders placed yet.",
                                  "ഓർഡറുകൾ ലഭ്യമല്ല.",
                                  "अभी तक कोई ऑर्डर नहीं है।",
                                  "ஆர்டர்கள் எதுவும் இல்லை.",
                                ),
                                style: TextStyle(fontSize: 16, color: Colors.grey.shade600),
                              ),
                              const SizedBox(height: 8),
                              Text(
                                L10n.get(
                                  "Orders from the marketplace will appear here.",
                                  "വിപണിയിലെ ഓർഡറുകൾ ഇവിടെ കാണാം.",
                                  "मार्केटप्लेस से ऑर्डर यहां दिखाई देंगे।",
                                  "சந்தையிலிருந்து வரும் ஆர்டர்கள் இங்கே தோன்றும்.",
                                ),
                                style: const TextStyle(fontSize: 14, color: Color(0xFF475569)),
                              ),
                            ],
                          ),
                        ),
                      ],
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.all(16),
                      itemCount: _orders.length,
                      itemBuilder: (context, index) {
                        final order = _orders[index];
                        final statusColor = _getStatusColor(order.status);

                        return Card(
                          elevation: 2,
                          margin: const EdgeInsets.only(bottom: 14),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                          ),
                          child: Padding(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                  children: [
                                    Text(
                                      "Order #${order.id}",
                                      style: const TextStyle(
                                        fontSize: 14,
                                        fontWeight: FontWeight.bold,
                                        color: Colors.grey,
                                      ),
                                    ),
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                                      decoration: BoxDecoration(
                                        color: statusColor.withOpacity(0.12),
                                        borderRadius: BorderRadius.circular(20),
                                        border: Border.all(color: statusColor.withOpacity(0.5)),
                                      ),
                                      child: Text(
                                        order.status,
                                        style: TextStyle(
                                          color: statusColor,
                                          fontSize: 12,
                                          fontWeight: FontWeight.bold,
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 10),
                                Text(
                                  order.productName,
                                  style: const TextStyle(
                                    fontSize: 18,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                                const SizedBox(height: 6),
                                Row(
                                  children: [
                                    Text(
                                      "${order.quantity} ${order.unit} @ ₹${order.pricePerUnit}/${order.unit}",
                                      style: TextStyle(color: Colors.grey.shade700, fontSize: 13),
                                    ),
                                    const Spacer(),
                                    Text(
                                      "₹${order.totalAmount}",
                                      style: const TextStyle(
                                        fontSize: 18,
                                        fontWeight: FontWeight.bold,
                                        color: Colors.green,
                                      ),
                                    ),
                                  ],
                                ),
                                if (order.deliveryAddress != null && order.deliveryAddress!.isNotEmpty) ...[
                                  const SizedBox(height: 6),
                                  Row(
                                    children: [
                                      const Icon(Icons.location_on_outlined, size: 14, color: Colors.grey),
                                      const SizedBox(width: 4),
                                      Expanded(
                                        child: Text(
                                          order.deliveryAddress!,
                                          style: TextStyle(fontSize: 12, color: Colors.grey.shade600),
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                      ),
                                    ],
                                  ),
                                ],
                                const Divider(height: 20),
                                Wrap(
                                  spacing: 8,
                                  runSpacing: 8,
                                  crossAxisAlignment: WrapCrossAlignment.center,
                                  children: [
                                    OutlinedButton.icon(
                                      onPressed: () {
                                        Navigator.push(
                                          context,
                                          MaterialPageRoute(
                                            builder: (_) => TrackOrderScreen(orderId: order.id),
                                          ),
                                        );
                                      },
                                      icon: const Icon(Icons.local_shipping_outlined, size: 16),
                                      label: Text(
                                        L10n.get("Track", "ട്രാക്ക്", "ट्रैक", "தடமறி"),
                                        style: const TextStyle(fontSize: 12),
                                      ),
                                      style: OutlinedButton.styleFrom(
                                        foregroundColor: Colors.green,
                                        side: const BorderSide(color: Colors.green),
                                      ),
                                    ),
                                    OutlinedButton.icon(
                                      onPressed: () {
                                        Navigator.push(
                                          context,
                                          MaterialPageRoute(
                                            builder: (_) => InvoiceScreen(orderId: order.id),
                                          ),
                                        );
                                      },
                                      icon: const Icon(Icons.receipt_long, size: 16),
                                      label: Text(
                                        L10n.get("Invoice", "ഇൻവോയ്സ്", "रसीद", "விலைப்பட்டியல்"),
                                        style: const TextStyle(fontSize: 12),
                                      ),
                                      style: OutlinedButton.styleFrom(
                                        foregroundColor: Colors.teal,
                                        side: const BorderSide(color: Colors.teal),
                                      ),
                                    ),
                                    if (!widget.isFarmerView && order.status.toUpperCase() == 'DELIVERED')
                                      _reviewedOrderIds.contains(order.id)
                                          ? Row(
                                              mainAxisSize: MainAxisSize.min,
                                              children: [
                                                const Icon(Icons.check_circle_outline, size: 16, color: Colors.green),
                                                const SizedBox(width: 4),
                                                Text(
                                                  L10n.get("Reviewed", "വിലയിരുത്തി", "समीक्षा की गई", "மதிப்பிடப்பட்டது"),
                                                  style: const TextStyle(
                                                    fontSize: 12,
                                                    color: Colors.green,
                                                    fontWeight: FontWeight.w600,
                                                  ),
                                                ),
                                              ],
                                            )
                                          : OutlinedButton.icon(
                                              onPressed: () => _openReviewSheet(order),
                                              icon: const Icon(Icons.star_outline, size: 16, color: Colors.amber),
                                              label: Text(
                                                L10n.get("Rate", "വിലയിരുത്തുക", "रेट करें", "மதிப்பிடு"),
                                                style: const TextStyle(fontSize: 12),
                                              ),
                                              style: OutlinedButton.styleFrom(
                                                foregroundColor: Colors.green.shade800,
                                                side: BorderSide(color: Colors.green.shade700),
                                              ),
                                            ),
                                    // Status Advance Action for Farmer
                                    if (widget.isFarmerView) ...[
                                      if (order.status.toUpperCase() == 'PENDING')
                                        ElevatedButton(
                                          onPressed: () => _updateOrderStatus(order, 'CONFIRMED'),
                                          style: ElevatedButton.styleFrom(
                                            backgroundColor: Colors.blue,
                                            foregroundColor: Colors.white,
                                            padding: const EdgeInsets.symmetric(horizontal: 12),
                                          ),
                                          child: const Text("Confirm", style: TextStyle(fontSize: 12)),
                                        )
                                      else if (order.status.toUpperCase() == 'CONFIRMED')
                                        ElevatedButton(
                                          onPressed: () => _updateOrderStatus(order, 'SHIPPED'),
                                          style: ElevatedButton.styleFrom(
                                            backgroundColor: Colors.purple,
                                            foregroundColor: Colors.white,
                                            padding: const EdgeInsets.symmetric(horizontal: 12),
                                          ),
                                          child: const Text("Ship", style: TextStyle(fontSize: 12)),
                                        )
                                      else if (order.status.toUpperCase() == 'SHIPPED')
                                        ElevatedButton(
                                          onPressed: () => _updateOrderStatus(order, 'DELIVERED'),
                                          style: ElevatedButton.styleFrom(
                                            backgroundColor: Colors.green,
                                            foregroundColor: Colors.white,
                                            padding: const EdgeInsets.symmetric(horizontal: 12),
                                          ),
                                          child: const Text("Deliver", style: TextStyle(fontSize: 12)),
                                        ),
                                    ],
                                  ],
                                ),
                              ],
                            ),
                          ),
                        );
                      },
                    ),
            ),
    );
  }
}

class _ReviewOrderSheet extends StatefulWidget {
  final OrderModel order;

  const _ReviewOrderSheet({required this.order});

  @override
  State<_ReviewOrderSheet> createState() => _ReviewOrderSheetState();
}

class _ReviewOrderSheetState extends State<_ReviewOrderSheet> {
  final TextEditingController _commentController = TextEditingController();
  int _selectedRating = 0;
  bool _isSubmitting = false;

  @override
  void dispose() {
    _commentController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    setState(() => _isSubmitting = true);
    try {
      await OrdersService.submitReview(
        orderId: widget.order.id,
        rating: _selectedRating,
        comment: _commentController.text,
      );
      if (mounted) {
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _isSubmitting = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e.toString().replaceFirst('Exception: ', '')),
          backgroundColor: Colors.red,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        left: 20,
        right: 20,
        top: 20,
        bottom: MediaQuery.of(context).viewInsets.bottom + 20,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            L10n.get(
              "Rate Order #${widget.order.id}",
              "ഓർഡർ #${widget.order.id} വിലയിരുത്തുക",
              "ऑर्डर #${widget.order.id} को रेट करें",
              "ஆர்டர் #${widget.order.id} ஐ மதிப்பிடவும்",
            ),
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 4),
          Text(
            widget.order.productName,
            style: const TextStyle(fontSize: 14, color: Color(0xFF475569)),
          ),
          const SizedBox(height: 16),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: List.generate(5, (index) {
              final starValue = index + 1;
              return IconButton(
                iconSize: 36,
                onPressed: _isSubmitting
                    ? null
                    : () => setState(() => _selectedRating = starValue),
                icon: Icon(
                  starValue <= _selectedRating ? Icons.star : Icons.star_border,
                  color: Colors.amber,
                ),
              );
            }),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _commentController,
            maxLines: 3,
            maxLength: 1000,
            enabled: !_isSubmitting,
            decoration: InputDecoration(
              labelText: L10n.get(
                "Comment (optional)",
                "അഭിപ്രായം (ഐച്ഛികം)",
                "टिप्पणी (वैकल्पिक)",
                "கருத்து (விருப்பத்திற்குரியது)",
              ),
              border: const OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton(
              onPressed: (_selectedRating < 1 || _isSubmitting) ? null : _submit,
              style: ElevatedButton.styleFrom(
                backgroundColor: Colors.green,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 14),
              ),
              child: Text(
                _isSubmitting
                    ? L10n.get("Submitting...", "സമർപ്പിക്കുന്നു...", "भेजा जा रहा है...", "சமர்ப்பிக்கிறது...")
                    : L10n.get("Submit Review", "അഭിപ്രായം സമർപ്പിക്കുക", "समीक्षा भेजें", "மதிப்பாய்வை சமர்ப்பிக்கவும்"),
              ),
            ),
          ),
        ],
      ),
    );
  }
}