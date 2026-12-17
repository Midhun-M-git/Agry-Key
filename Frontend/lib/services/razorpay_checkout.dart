import 'package:razorpay_flutter/razorpay_flutter.dart' as razorpay;

class RazorpayPaymentResult {
  const RazorpayPaymentResult({
    required this.paymentId,
    required this.orderId,
    required this.signature,
  });

  final String? paymentId;
  final String? orderId;
  final String? signature;
}

class RazorpayPaymentFailure {
  const RazorpayPaymentFailure({
    required this.code,
    required this.message,
    required this.isCancelled,
  });

  final int? code;
  final String? message;
  final bool isCancelled;
}

abstract interface class RazorpayCheckout {
  void open({
    required Map<String, dynamic> options,
    required void Function(RazorpayPaymentResult result) onSuccess,
    required void Function(RazorpayPaymentFailure failure) onFailure,
    required void Function(String? walletName) onExternalWallet,
  });

  void clear();
}

class RazorpayFlutterCheckout implements RazorpayCheckout {
  RazorpayFlutterCheckout() {
    _razorpay.on(
      razorpay.Razorpay.EVENT_PAYMENT_SUCCESS,
      _handlePaymentSuccess,
    );
    _razorpay.on(
      razorpay.Razorpay.EVENT_PAYMENT_ERROR,
      _handlePaymentFailure,
    );
    _razorpay.on(
      razorpay.Razorpay.EVENT_EXTERNAL_WALLET,
      _handleExternalWallet,
    );
  }

  final razorpay.Razorpay _razorpay = razorpay.Razorpay();

  void Function(RazorpayPaymentResult result)? _onSuccess;
  void Function(RazorpayPaymentFailure failure)? _onFailure;
  void Function(String? walletName)? _onExternalWallet;

  @override
  void open({
    required Map<String, dynamic> options,
    required void Function(RazorpayPaymentResult result) onSuccess,
    required void Function(RazorpayPaymentFailure failure) onFailure,
    required void Function(String? walletName) onExternalWallet,
  }) {
    _onSuccess = onSuccess;
    _onFailure = onFailure;
    _onExternalWallet = onExternalWallet;
    _razorpay.open(options);
  }

  void _handlePaymentSuccess(razorpay.PaymentSuccessResponse response) {
    _onSuccess?.call(
      RazorpayPaymentResult(
        paymentId: response.paymentId,
        orderId: response.orderId,
        signature: response.signature,
      ),
    );
  }

  void _handlePaymentFailure(razorpay.PaymentFailureResponse response) {
    _onFailure?.call(
      RazorpayPaymentFailure(
        code: response.code,
        message: response.message,
        isCancelled:
            response.code == razorpay.Razorpay.PAYMENT_CANCELLED,
      ),
    );
  }

  void _handleExternalWallet(razorpay.ExternalWalletResponse response) {
    _onExternalWallet?.call(response.walletName);
  }

  @override
  void clear() {
    _onSuccess = null;
    _onFailure = null;
    _onExternalWallet = null;
    _razorpay.clear();
  }
}
