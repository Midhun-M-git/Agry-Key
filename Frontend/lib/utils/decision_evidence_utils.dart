/// Whether a crop alternative has complete, verified financial evidence.
///
/// Keep this predicate shared by dashboard and crop-advisory surfaces so that
/// an alternative is never presented as financially verified in only one view.
bool isVerifiedFinancialScenario(Object? value) {
  if (value is! Map) return false;

  final expectedNet = value['expected_net_profit_inr'];
  final totalCost = value['total_cultivation_cost_inr'];
  return value['forecast_verified'] == true &&
      expectedNet is num &&
      expectedNet.isFinite &&
      totalCost is num &&
      totalCost.isFinite &&
      totalCost > 0;
}
