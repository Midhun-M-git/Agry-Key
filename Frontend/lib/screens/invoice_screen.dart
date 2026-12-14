import 'dart:io';
import 'package:flutter/material.dart';
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';
import '../services/payment_service.dart';
import '../utils/localization.dart';

class InvoiceScreen extends StatefulWidget {
  final int? orderId;

  const InvoiceScreen({super.key, this.orderId});

  @override
  State<InvoiceScreen> createState() => _InvoiceScreenState();
}

class _InvoiceScreenState extends State<InvoiceScreen> {
  final PaymentService _paymentService = const PaymentService();

  int? _orderId;
  bool _isLoading = true;
  bool _isDownloading = false;
  String? _errorMessage;
  Map<String, dynamic>? _orderData;

  @override
  void initState() {
    super.initState();
    _orderId = widget.orderId;
    if (_orderId == null || _orderId! <= 0) {
      _isLoading = false;
      _errorMessage = 'Open the invoice from a real order in My Orders.';
    } else {
      _loadOrderDetails();
    }
  }

  Future<void> _loadOrderDetails() async {
    final orderId = _orderId;
    if (orderId == null || orderId <= 0) return;
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final data = await _paymentService.getOrder(orderId);
      if (!mounted) return;
      setState(() {
        _orderData = data;
        _isLoading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _orderData = null;
        _isLoading = false;
        _errorMessage =
            'Order details could not be loaded. Check your connection and try again.';
      });
    }
  }

  Future<void> _downloadPdf() async {
    final orderId = _orderId;
    if (orderId == null || orderId <= 0) return;
    setState(() {
      _isDownloading = true;
    });

    try {
      final pdfBytes = await _paymentService.downloadInvoicePdf(orderId);
      if (!mounted) return;
      final directory = await getApplicationDocumentsDirectory();
      final file = File(
          '${directory.path}${Platform.pathSeparator}AgryKey_Invoice_$orderId.pdf');
      await file.writeAsBytes(pdfBytes, flush: true);
      await OpenFilex.open(file.path);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: Colors.green.shade800,
          content: Text(
            "Order PDF saved to ${file.path}",
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: Colors.red.shade800,
          content: Text(
            "Could not save the order PDF: ${e.toString().replaceFirst("Exception: ", "")}",
          ),
        ),
      );
    } finally {
      if (mounted) {
        setState(() {
          _isDownloading = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF7FAF7),
      appBar: AppBar(
        title: const Text("Order receipt",
            style: TextStyle(fontWeight: FontWeight.bold)),
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _loadOrderDetails,
          ),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator())
          : _orderData == null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24.0),
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        const Icon(Icons.receipt_long_outlined,
                            size: 64, color: Colors.grey),
                        const SizedBox(height: 16),
                        Text(
                          L10n.get(
                            _errorMessage ?? "Order data is not available.",
                            "നിലവിൽ വിവരങ്ങൾ ലഭ്യമല്ല.",
                            "इस समय कोई डेटा उपलब्ध नहीं है।",
                            "இந்த நேரத்தில் தரவு எதுவும் கிடைக்கவில்லை.",
                          ),
                          style:
                              const TextStyle(fontSize: 16, color: Colors.grey),
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 16),
                        ElevatedButton.icon(
                          onPressed: _loadOrderDetails,
                          icon: const Icon(Icons.refresh),
                          label: const Text("Retry"),
                        ),
                      ],
                    ),
                  ),
                )
              : SingleChildScrollView(
                  padding: const EdgeInsets.all(16),
                  child: Card(
                    elevation: 3,
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12)),
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          // Header
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    "AGRI KEY",
                                    style: TextStyle(
                                      fontSize: 22,
                                      fontWeight: FontWeight.bold,
                                      color: Colors.green.shade800,
                                      letterSpacing: 1.2,
                                    ),
                                  ),
                                  const Text(
                                    "Smart Agricultural Platform",
                                    style: TextStyle(
                                        fontSize: 12, color: Colors.grey),
                                  ),
                                ],
                              ),
                              Container(
                                padding: const EdgeInsets.symmetric(
                                    horizontal: 10, vertical: 5),
                                decoration: BoxDecoration(
                                  color: Colors.green.shade50,
                                  borderRadius: BorderRadius.circular(6),
                                  border:
                                      Border.all(color: Colors.green.shade300),
                                ),
                                child: Text(
                                  "ORDER RECEIPT",
                                  style: TextStyle(
                                    fontSize: 11,
                                    fontWeight: FontWeight.bold,
                                    color: Colors.green.shade800,
                                  ),
                                ),
                              ),
                            ],
                          ),

                          const Divider(height: 30),

                          // Meta
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              _labelValue(
                                "Receipt Number",
                                "INV-${_orderId?.toString().padLeft(6, '0') ?? 'not available'}",
                              ),
                              _labelValue(
                                "Date",
                                _orderData?["created_at"]
                                        ?.toString()
                                        .split('T')
                                        .first ??
                                    'Not provided',
                              ),
                            ],
                          ),

                          const SizedBox(height: 16),

                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              _labelValue(
                                "Seller / Producer",
                                "${_orderData?["farmer_name"] ?? 'Seller not provided'}",
                              ),
                              _labelValue(
                                "Buyer",
                                "${_orderData?["buyer_name"] ?? 'Buyer not provided'}",
                              ),
                            ],
                          ),

                          const SizedBox(height: 12),
                          _labelValue(
                            "Delivery Destination",
                            "${_orderData?["delivery_address"] ?? 'Address not provided'}",
                          ),

                          const Divider(height: 30),

                          // Items Table
                          const Text(
                            "Produce Particulars",
                            style: TextStyle(
                                fontWeight: FontWeight.bold, fontSize: 15),
                          ),
                          const SizedBox(height: 10),

                          Container(
                            padding: const EdgeInsets.all(12),
                            decoration: BoxDecoration(
                              color: Colors.grey.shade100,
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Column(
                              children: [
                                Row(
                                  mainAxisAlignment:
                                      MainAxisAlignment.spaceBetween,
                                  children: const [
                                    Text("Item",
                                        style: TextStyle(
                                            fontWeight: FontWeight.w600,
                                            fontSize: 12)),
                                    Text("Qty",
                                        style: TextStyle(
                                            fontWeight: FontWeight.w600,
                                            fontSize: 12)),
                                    Text("Rate",
                                        style: TextStyle(
                                            fontWeight: FontWeight.w600,
                                            fontSize: 12)),
                                    Text("Subtotal",
                                        style: TextStyle(
                                            fontWeight: FontWeight.w600,
                                            fontSize: 12)),
                                  ],
                                ),
                                const Divider(height: 16),
                                Row(
                                  mainAxisAlignment:
                                      MainAxisAlignment.spaceBetween,
                                  children: [
                                    Expanded(
                                      child: Text(
                                        "${_orderData?["product_name"] ?? 'Product not provided'}",
                                        style: const TextStyle(fontSize: 13),
                                      ),
                                    ),
                                    Text(
                                      "${_orderData?["quantity"] ?? 'Not provided'} ${_orderData?["unit"] ?? ''}",
                                      style: const TextStyle(fontSize: 13),
                                    ),
                                    const SizedBox(width: 16),
                                    Text(
                                      "INR ${_orderData?["price_per_unit"] ?? 'Not provided'}",
                                      style: const TextStyle(fontSize: 13),
                                    ),
                                    const SizedBox(width: 16),
                                    Text(
                                      "INR ${_orderData?["total_amount"] ?? 'Not provided'}",
                                      style: const TextStyle(
                                          fontWeight: FontWeight.w600,
                                          fontSize: 13),
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),

                          const SizedBox(height: 16),

                          // Total breakdown
                          const Divider(height: 20),
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              const Text(
                                "Grand Total",
                                style: TextStyle(
                                    fontSize: 16, fontWeight: FontWeight.bold),
                              ),
                              Text(
                                "INR ${_orderData?["total_amount"] ?? 'Not provided'}",
                                style: TextStyle(
                                  fontSize: 18,
                                  fontWeight: FontWeight.bold,
                                  color: Colors.green.shade800,
                                ),
                              ),
                            ],
                          ),

                          const SizedBox(height: 24),

                          // Download PDF Action Button
                          SizedBox(
                            width: double.infinity,
                            height: 50,
                            child: ElevatedButton.icon(
                              onPressed: _isDownloading || _orderId == null
                                  ? null
                                  : _downloadPdf,
                              icon: _isDownloading
                                  ? const SizedBox(
                                      width: 20,
                                      height: 20,
                                      child: CircularProgressIndicator(
                                        color: Colors.white,
                                        strokeWidth: 2,
                                      ),
                                    )
                                  : const Icon(Icons.picture_as_pdf),
                              label: const Text(
                                "Save order PDF",
                                style: TextStyle(
                                    fontSize: 15, fontWeight: FontWeight.bold),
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
                      ),
                    ),
                  ),
                ),
    );
  }

  Widget _labelValue(String label, String value) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: const TextStyle(fontSize: 11, color: Colors.grey)),
        const SizedBox(height: 2),
        Text(value,
            style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
      ],
    );
  }
}
