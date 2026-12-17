import 'package:agrikey/screens/payment_screen.dart';
import 'package:agrikey/services/payment_service.dart';
import 'package:agrikey/services/razorpay_checkout.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _FakePaymentService extends PaymentService {
  _FakePaymentService({
    this.gatewayOrder = const {
      'order_id': 42,
      'razorpay_order_id': 'order_test_42',
      'razorpay_key_id': 'rzp_test_public_key',
      'amount': 125.50,
      'currency': 'INR',
    },
    int failuresBeforeSuccess = 0,
  })  : verificationFailuresRemaining = failuresBeforeSuccess,
        super();

  final Map<String, dynamic> gatewayOrder;
  int verificationFailuresRemaining;
  int createOrderCalls = 0;
  int confirmCodCalls = 0;
  int verifyCalls = 0;
  int? createdOrderId;
  String? verifiedRazorpayOrderId;
  String? verifiedRazorpayPaymentId;
  String? verifiedRazorpaySignature;

  @override
  Future<Map<String, dynamic>> createPaymentOrder(int orderId) async {
    createOrderCalls++;
    createdOrderId = orderId;
    return gatewayOrder;
  }

  @override
  Future<Map<String, dynamic>> verifyPayment({
    required String razorpayOrderId,
    required String razorpayPaymentId,
    required String razorpaySignature,
  }) async {
    verifyCalls++;
    verifiedRazorpayOrderId = razorpayOrderId;
    verifiedRazorpayPaymentId = razorpayPaymentId;
    verifiedRazorpaySignature = razorpaySignature;

    if (verificationFailuresRemaining > 0) {
      verificationFailuresRemaining--;
      throw Exception('Temporary verification failure');
    }

    return {
      'status': 'SUCCESS',
      'order_status': 'CONFIRMED',
      'order_id': 42,
      'payment_id': 501,
    };
  }

  @override
  Future<Map<String, dynamic>> confirmCodPayment(int orderId) async {
    confirmCodCalls++;
    createdOrderId = orderId;
    return {'id': 601};
  }
}

class _FakeRazorpayCheckout implements RazorpayCheckout {
  Map<String, dynamic>? openedOptions;
  void Function(RazorpayPaymentResult result)? _onSuccess;
  void Function(RazorpayPaymentFailure failure)? _onFailure;
  void Function(String? walletName)? _onExternalWallet;
  bool cleared = false;

  @override
  void open({
    required Map<String, dynamic> options,
    required void Function(RazorpayPaymentResult result) onSuccess,
    required void Function(RazorpayPaymentFailure failure) onFailure,
    required void Function(String? walletName) onExternalWallet,
  }) {
    openedOptions = options;
    _onSuccess = onSuccess;
    _onFailure = onFailure;
    _onExternalWallet = onExternalWallet;
  }

  void succeed(RazorpayPaymentResult result) => _onSuccess?.call(result);

  void fail(RazorpayPaymentFailure failure) => _onFailure?.call(failure);

  void selectExternalWallet(String? walletName) =>
      _onExternalWallet?.call(walletName);

  @override
  void clear() {
    cleared = true;
    _onSuccess = null;
    _onFailure = null;
    _onExternalWallet = null;
  }
}

Widget _paymentApp({
  required _FakePaymentService paymentService,
  required _FakeRazorpayCheckout checkout,
}) {
  return MaterialApp(
    home: PaymentScreen(
      orderId: 42,
      totalAmount: 125.50,
      productName: 'Tomatoes',
      quantity: 5,
      unit: 'kg',
      paymentService: paymentService,
      razorpayCheckout: checkout,
    ),
  );
}

Future<void> _startOnlineCheckout(WidgetTester tester) async {
  final onlineOption = find.text('Razorpay Online Payment');
  await tester.ensureVisible(onlineOption);
  await tester.tap(onlineOption);
  await tester.pumpAndSettle();
  final payButton = find.text('Pay INR 125.50');
  await tester.ensureVisible(payButton);
  await tester.tap(payButton);
  // Checkout remains active with an indeterminate progress indicator until
  // the fake SDK emits a success or failure callback.
  await tester.pump();
  await tester.pump();
}

void main() {
  testWidgets('creates a backend order, verifies Razorpay callback, and confirms',
      (tester) async {
    final paymentService = _FakePaymentService();
    final checkout = _FakeRazorpayCheckout();
    await tester.pumpWidget(
      _paymentApp(paymentService: paymentService, checkout: checkout),
    );

    await _startOnlineCheckout(tester);

    expect(paymentService.createOrderCalls, 1);
    expect(paymentService.createdOrderId, 42);
    expect(checkout.openedOptions, isNotNull);
    expect(checkout.openedOptions!['key'], 'rzp_test_public_key');
    expect(checkout.openedOptions!['order_id'], 'order_test_42');
    expect(checkout.openedOptions!['amount'], 12550);
    expect(checkout.openedOptions!['currency'], 'INR');

    checkout.succeed(
      const RazorpayPaymentResult(
        paymentId: 'pay_test_42',
        orderId: 'order_test_42',
        signature: 'signature_test_42',
      ),
    );
    await tester.pumpAndSettle();

    expect(paymentService.verifyCalls, 1);
    expect(paymentService.verifiedRazorpayOrderId, 'order_test_42');
    expect(paymentService.verifiedRazorpayPaymentId, 'pay_test_42');
    expect(paymentService.verifiedRazorpaySignature, 'signature_test_42');
    expect(find.text('Payment Confirmed Successfully'), findsOneWidget);
    expect(find.text('pay_test_42'), findsOneWidget);

    await tester.pumpWidget(const SizedBox.shrink());
    expect(checkout.cleared, isTrue);
  });

  testWidgets('handles checkout cancellation without verifying or confirming',
      (tester) async {
    final paymentService = _FakePaymentService();
    final checkout = _FakeRazorpayCheckout();
    await tester.pumpWidget(
      _paymentApp(paymentService: paymentService, checkout: checkout),
    );

    await _startOnlineCheckout(tester);
    checkout.fail(
      const RazorpayPaymentFailure(
        code: 2,
        message: 'User cancelled checkout',
        isCancelled: true,
      ),
    );
    await tester.pumpAndSettle();

    expect(paymentService.verifyCalls, 0);
    expect(find.textContaining('Payment was cancelled'), findsOneWidget);
    expect(find.text('Payment Confirmed Successfully'), findsNothing);
    expect(find.textContaining('Cash on Delivery'), findsWidgets);
  });

  testWidgets('shows gateway failure without marking the order paid',
      (tester) async {
    final paymentService = _FakePaymentService();
    final checkout = _FakeRazorpayCheckout();
    await tester.pumpWidget(
      _paymentApp(paymentService: paymentService, checkout: checkout),
    );

    await _startOnlineCheckout(tester);
    checkout.fail(
      const RazorpayPaymentFailure(
        code: 100,
        message: 'Network unavailable',
        isCancelled: false,
      ),
    );
    await tester.pumpAndSettle();

    expect(paymentService.verifyCalls, 0);
    expect(find.textContaining('Razorpay could not complete the payment'), findsOneWidget);
    expect(find.textContaining('Network unavailable'), findsOneWidget);
    expect(find.text('Payment Confirmed Successfully'), findsNothing);
  });

  testWidgets('retries server verification instead of opening a second checkout',
      (tester) async {
    final paymentService = _FakePaymentService(failuresBeforeSuccess: 1);
    final checkout = _FakeRazorpayCheckout();
    await tester.pumpWidget(
      _paymentApp(paymentService: paymentService, checkout: checkout),
    );

    await _startOnlineCheckout(tester);
    checkout.succeed(
      const RazorpayPaymentResult(
        paymentId: 'pay_test_retry',
        orderId: 'order_test_42',
        signature: 'signature_test_retry',
      ),
    );
    await tester.pumpAndSettle();

    expect(find.textContaining('Do not pay again'), findsOneWidget);
    expect(find.text('Retry Payment Verification'), findsOneWidget);
    expect(paymentService.createOrderCalls, 1);
    expect(paymentService.verifyCalls, 1);

    final retryButton = find.text('Retry Payment Verification');
    await tester.ensureVisible(retryButton);
    await tester.tap(retryButton);
    await tester.pumpAndSettle();

    expect(paymentService.createOrderCalls, 1);
    expect(paymentService.verifyCalls, 2);
    expect(find.text('Payment Confirmed Successfully'), findsOneWidget);
  });

  testWidgets('does not open checkout with a placeholder gateway key',
      (tester) async {
    final paymentService = _FakePaymentService(
      gatewayOrder: const {
        'order_id': 42,
        'razorpay_order_id': 'order_mock_42',
        'razorpay_key_id': 'rzp_test_placeholder',
        'amount': 125.50,
        'currency': 'INR',
      },
    );
    final checkout = _FakeRazorpayCheckout();
    await tester.pumpWidget(
      _paymentApp(paymentService: paymentService, checkout: checkout),
    );

    await _startOnlineCheckout(tester);

    expect(checkout.openedOptions, isNull);
    expect(find.textContaining('Online payment is not configured'), findsOneWidget);
    expect(find.text('Payment Confirmed Successfully'), findsNothing);
  });

  testWidgets('rejects an amount that rounds below one paise with clear guidance',
      (tester) async {
    final paymentService = _FakePaymentService(
      gatewayOrder: const {
        'order_id': 42,
        'razorpay_order_id': 'order_test_42',
        'razorpay_key_id': 'rzp_test_public_key',
        'amount': 0.001,
        'currency': 'INR',
      },
    );
    final checkout = _FakeRazorpayCheckout();
    await tester.pumpWidget(
      _paymentApp(paymentService: paymentService, checkout: checkout),
    );

    await _startOnlineCheckout(tester);

    expect(checkout.openedOptions, isNull);
    expect(find.textContaining('invalid or too small'), findsOneWidget);
    expect(find.textContaining('choose Cash on Delivery'), findsOneWidget);
    expect(find.text('Payment Confirmed Successfully'), findsNothing);
  });

  testWidgets('keeps COD confirmation on the backend path', (tester) async {
    final paymentService = _FakePaymentService();
    final checkout = _FakeRazorpayCheckout();
    await tester.pumpWidget(
      _paymentApp(paymentService: paymentService, checkout: checkout),
    );

    final codButton = find.text('Confirm Cash On Delivery (INR 125.50)');
    await tester.ensureVisible(codButton);
    await tester.tap(codButton);
    await tester.pumpAndSettle();

    expect(paymentService.confirmCodCalls, 1);
    expect(paymentService.createdOrderId, 42);
    expect(paymentService.createOrderCalls, 0);
    expect(checkout.openedOptions, isNull);
    expect(find.text('Cash on Delivery Order Confirmed'), findsOneWidget);
  });
}
