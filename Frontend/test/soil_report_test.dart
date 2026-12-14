import 'package:agrikey/services/soil_service.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('incomplete soil reports do not invent nutrients or lab results', () {
    final report = SoilReportItem.fromJson({'nitrogen_status': 'NOT_PROVIDED'});
    expect(report.phLevel, isNull);
    expect(report.organicCarbonPercent, isNull);
    expect(report.nitrogenStatus, 'Unknown');
    expect(report.phosphorusStatus, 'Unknown');
    expect(report.potassiumStatus, 'Unknown');
    expect(report.testingLabName, 'Not reported');
  });
}
