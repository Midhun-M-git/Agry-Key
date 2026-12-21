import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/widgets/market_trip_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  testWidgets('trip fuel and driver costs expire across Indian midnight',
      (tester) async {
    SharedPreferences.setMockInitialValues(
        {'trip_v1_1_fuel': 'diesel', 'trip_v1_1_kmpl': 10.0});
    ApiService.clientOverride = MockClient((_) async => http.Response(
        '{"routes":[{"id":"a","name":"Market","outbound_km":5,"return_km":5}]}',
        200));
    addTearDown(() => ApiService.clientOverride = null);
    var now = DateTime.utc(2026, 12, 31, 18, 29);
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MarketTripCard(
                plotId: 1, rates: const {}, ml: false, now: () => now))));
    await tester.pumpAndSettle();
    Future<void> press(String label) async {
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
    }

    final fields = find.byType(TextFormField);
    await press('Confirm trip costs');
    await press('Calculate');
    expect(find.text('Check this value'), findsNWidgets(2));
    await tester.enterText(fields.first, '90');
    await tester.enterText(fields.last, '20');
    await tester.pumpAndSettle();
    expect(find.text('Check this value'), findsNothing);
    await press('Calculate');
    expect(find.textContaining('110.00 / round trip'), findsOneWidget);
    await press('Edit costs');
    now = DateTime.utc(2026, 12, 31, 18, 30);
    await press('Calculate');
    expect(find.textContaining('A new day'), findsOneWidget);
    expect(find.textContaining('110.00 / round trip'), findsNothing);
    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getString('trip_v1_1_a_driver_date'), '2026-12-31');
    await press('Confirm trip costs');
    expect(find.text('90.0'), findsNothing);
    expect(find.text('20.0'), findsNothing);
  });
}
