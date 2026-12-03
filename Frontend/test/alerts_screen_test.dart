import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/models/notification.dart';
import 'package:agrikey/screens/alerts_screen.dart';
import 'package:agrikey/services/alerts_service.dart';

Widget createTestApp({required Widget child}) {
  return ProviderScope(
    child: MaterialApp(
      locale: const Locale('en'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      home: child,
    ),
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  tearDown(() {
    AlertsService.mockFetchAlerts = null;
  });

  group('AlertsScreen Product Path Tests', () {
    testWidgets('Shows server empty state when notifications list is empty', (tester) async {
      AlertsService.mockFetchAlerts = ({bool unreadOnly = false, String? alertType}) async {
        return [];
      };

      await tester.pumpWidget(createTestApp(child: const AlertsScreen()));
      await tester.pumpAndSettle();

      expect(find.byType(AlertsScreen), findsOneWidget);
      expect(find.text('No active severe weather alerts for your district'), findsOneWidget);
      expect(find.byIcon(Icons.notifications_none), findsWidgets);
    });

    testWidgets('Shows error state with retry button when fetch throws', (tester) async {
      AlertsService.mockFetchAlerts = ({bool unreadOnly = false, String? alertType}) async {
        throw Exception('Server unreachable');
      };

      await tester.pumpWidget(createTestApp(child: const AlertsScreen()));
      await tester.pumpAndSettle();

      expect(find.textContaining('Server unreachable'), findsOneWidget);
      expect(find.text('Try Again'), findsOneWidget);
    });

    testWidgets('Renders list with unread badge, source, timestamp, and filter chips', (tester) async {
      final now = DateTime.now();
      final sampleAlerts = [
        AppNotification(
          id: 1,
          title: 'Heavy Rainfall Warning',
          message: 'IMD expects heavy rain in Palakkad for next 24 hours.',
          alertType: 'WEATHER',
          isRead: false,
          createdAt: now,
          metadata: {'source': 'IMD Live Alert'},
        ),
        AppNotification(
          id: 2,
          title: 'Order Delivered',
          message: 'Order #42 has been delivered successfully.',
          alertType: 'ORDER',
          isRead: true,
          createdAt: now.subtract(const Duration(hours: 3)),
          metadata: {'source': 'Farmer Direct Order'},
        ),
      ];

      AlertsService.mockFetchAlerts = ({bool unreadOnly = false, String? alertType}) async {
        if (alertType == 'WEATHER') {
          return [sampleAlerts[0]];
        } else if (alertType == 'ORDER') {
          return [sampleAlerts[1]];
        }
        return sampleAlerts;
      };

      await tester.pumpWidget(createTestApp(child: const AlertsScreen()));
      await tester.pumpAndSettle();

      // AppBar title shows unread count (1)
      expect(find.text('Weather Alerts (1)'), findsOneWidget);

      // Filter chips show All, Weather, Orders
      expect(find.text('All'), findsOneWidget);
      expect(find.text('Weather'), findsOneWidget);
      expect(find.text('Orders'), findsOneWidget);

      // Notification cards
      expect(find.text('Heavy Rainfall Warning'), findsOneWidget);
      expect(find.text('Order Delivered'), findsOneWidget);

      // Unread badge "NEW" present on the unread alert
      expect(find.text('NEW'), findsOneWidget);

      // Sources
      expect(find.text('IMD Live Alert'), findsOneWidget);
      expect(find.text('Farmer Direct Order'), findsOneWidget);
    });
  });
}
