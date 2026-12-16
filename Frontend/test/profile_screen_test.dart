import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/core/locale_provider.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/screens/edit_profile_screen.dart';
import 'package:agrikey/screens/profile_screen.dart';
import 'package:agrikey/services/decision_service.dart';
import 'package:agrikey/utils/localization.dart';

void _resetAppState() {
  AppState.activeFarm = const LocationState();
  AppState.selectedLanguage = 'English';
  AppState.selectedRole = '';
  AppState.userName = '';
  AppState.userLocation = '';
  AppState.userOccupation = '';
  AppState.phoneNumber = '';
  AppState.farmName = '';
  AppState.mainCrop = '';
  AppState.userCrop = '';
  AppState.district = '';
  AppState.state = '';
  AppState.farmerProfileId = null;
  AppState.farmPayload = const {};
  L10n.setActiveLocale('en');
}

Widget _buildTestApp({
  required ProviderContainer container,
  required Widget child,
  double textScale = 1.0,
  bool disableAnimations = false,
}) {
  return UncontrolledProviderScope(
    container: container,
    child: Consumer(
      builder: (context, ref, _) {
        final currentLocale = ref.watch(localeProvider);
        return MaterialApp(
          locale: currentLocale,
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: const [
            AppLocalizations.delegate,
            GlobalMaterialLocalizations.delegate,
            GlobalWidgetsLocalizations.delegate,
            GlobalCupertinoLocalizations.delegate,
          ],
          home: Builder(
            builder: (ctx) {
              final mq = MediaQuery.of(ctx);
              return MediaQuery(
                data: mq.copyWith(
                  textScaler: TextScaler.linear(textScale),
                  disableAnimations: disableAnimations,
                ),
                child: child,
              );
            },
          ),
        );
      },
    ),
  );
}

class _FakeSavedFarmNotifier extends SavedFarmProfileNotifier {
  _FakeSavedFarmNotifier(super.ref, super.service, SavedFarmProfile? initial) {
    state = AsyncValue.data(initial);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    _resetAppState();
  });

  testWidgets('ProfileScreen displays real farmer and saved farm data', (
    tester,
  ) async {
    final container = ProviderContainer(
      overrides: [
        savedFarmProfileProvider.overrideWith((ref) {
          return _FakeSavedFarmNotifier(
            ref,
            ref.watch(decisionServiceProvider),
            SavedFarmProfile(
              farmerProfileId: 12,
              state: 'Kerala',
              district: 'Thrissur',
              totalAcreage: 3.5,
              plots: [
                Plot(
                  id: 1,
                  plotName: 'Riverbend Plot',
                  acreage: 3.5,
                  cropsCurrentlyGrown: const ['Paddy', 'Banana'],
                ),
              ],
            ),
          );
        }),
      ],
    );
    addTearDown(container.dispose);

    container.read(authProvider.notifier).setRole('FARMER');
    container.read(userProvider.notifier).update(
          userName: 'Anitha Nair',
          farmName: 'Green Valley Farm',
          mainCrop: 'Paddy',
        );
    container
        .read(locationProvider.notifier)
        .update(userLocation: 'Thrissur, Kerala');

    await tester.pumpWidget(
      _buildTestApp(container: container, child: const ProfileScreen()),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Anitha Nair'), findsOneWidget);
    expect(find.text('Farmer'), findsOneWidget);
    expect(find.text('Thrissur, Kerala'), findsOneWidget);
    expect(find.text('3.5 Acres'), findsOneWidget);
    expect(find.text('2'), findsOneWidget);
    expect(find.text('Paddy'), findsOneWidget);
    expect(find.text('My Orders'), findsOneWidget);
    expect(find.text('Help & Support'), findsOneWidget);
    expect(find.text('Logout'), findsOneWidget);
  });

  testWidgets(
    'ProfileScreen shows friendly empty farm prompt when no farm data is available',
    (tester) async {
      final container = ProviderContainer();
      addTearDown(container.dispose);

      await tester.pumpWidget(
        _buildTestApp(container: container, child: const ProfileScreen()),
      );
      await tester.pump();

      expect(find.text('Add your farm details'), findsOneWidget);
      expect(find.text('Location Not Set'), findsOneWidget);
    },
  );

  testWidgets(
    'ProfileScreen renders without overflow across compact and large viewports and reduced motion',
    (tester) async {
      const viewports = [Size(320, 640), Size(360, 800), Size(412, 915)];

      for (final size in viewports) {
        for (final scale in [1.0, 2.0]) {
          final container = ProviderContainer();
          tester.view.physicalSize = Size(size.width * 2.0, size.height * 2.0);
          tester.view.devicePixelRatio = 2.0;

          await tester.pumpWidget(
            _buildTestApp(
              container: container,
              textScale: scale,
              disableAnimations: true,
              child: const ProfileScreen(),
            ),
          );
          await tester.pump();
          expect(tester.takeException(), isNull);

          container.dispose();
          tester.view.resetPhysicalSize();
          tester.view.resetDevicePixelRatio();
        }
      }
    },
  );

  testWidgets(
    'Language picker switches across English, Malayalam, Hindi, and Tamil',
    (tester) async {
      final container = ProviderContainer();
      addTearDown(container.dispose);

      await tester.pumpWidget(
        _buildTestApp(container: container, child: const ProfileScreen()),
      );
      await tester.pump();

      // Switch to Malayalam
      await tester.ensureVisible(find.text('Language'));
      await tester.tap(find.text('Language'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      await tester.tap(find.text('മലയാളം'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.text('എന്റെ പ്രൊഫൈൽ'), findsOneWidget);
      expect(find.text('ലോഗൗട്ട്'), findsOneWidget);

      // Switch to Hindi
      await tester.ensureVisible(find.text('ഭാഷ'));
      await tester.tap(find.text('ഭാഷ'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      await tester.tap(find.text('हिन्दी'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.text('मेरी प्रोफ़ाइल'), findsOneWidget);
      expect(find.text('लॉगआउट'), findsOneWidget);

      // Switch to Tamil
      await tester.ensureVisible(find.text('भाषा'));
      await tester.tap(find.text('भाषा'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      await tester.tap(find.text('தமிழ்'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.text('என் சுயவிவரம்'), findsOneWidget);
      expect(find.text('வெளியேறு'), findsOneWidget);

      // Switch back to English
      await tester.ensureVisible(find.text('மொழி'));
      await tester.tap(find.text('மொழி'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      await tester.tap(find.text('English').last);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.text('My Profile'), findsOneWidget);
      expect(find.text('Logout'), findsOneWidget);
    },
  );

  testWidgets('EditProfileScreen validates and updates Riverpod & AppState', (
    tester,
  ) async {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    await tester.pumpWidget(
      _buildTestApp(container: container, child: const ProfileScreen()),
    );
    await tester.pump();

    await tester.tap(find.text('Edit'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 350));
    expect(find.byType(EditProfileScreen), findsOneWidget);

    // Attempt save with empty name triggers validation error
    await tester.ensureVisible(find.text('Save Changes'));
    await tester.tap(find.text('Save Changes'));
    await tester.pump();
    expect(find.text('Please enter your name'), findsOneWidget);

    // Fill all fields and save
    final fields = find.byType(TextFormField);
    await tester.enterText(fields.at(0), 'Meera Devi');
    await tester.enterText(fields.at(1), 'Palakkad, Kerala');
    await tester.enterText(fields.at(2), 'Organic Farmer');
    await tester.enterText(fields.at(3), 'Sunrise Farm');
    await tester.enterText(fields.at(4), 'Coconut');

    await tester.ensureVisible(find.text('Save Changes'));
    await tester.tap(find.text('Save Changes'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.byType(EditProfileScreen), findsNothing);
    expect(find.byType(ProfileScreen), findsOneWidget);
    expect(find.text('Meera Devi'), findsOneWidget);
    expect(find.text('Palakkad, Kerala'), findsOneWidget);
    expect(find.text('Coconut'), findsOneWidget);
    expect(AppState.userName, 'Meera Devi');
    expect(AppState.farmName, 'Sunrise Farm');

    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getString('user_name'), 'Meera Devi');
    expect(prefs.getString('farm_name'), 'Sunrise Farm');
  });

  testWidgets(
    'Logout confirmation clears tokens, state, and navigates to /login',
    (tester) async {
      SharedPreferences.setMockInitialValues({
        'access_token': 'dummy.access.token',
        'refresh_token': 'dummy.refresh.token',
        'user_name': 'Suresh',
      });

      final container = ProviderContainer();
      addTearDown(container.dispose);

      container.read(authProvider.notifier).setTokens(
            accessToken: 'dummy.access.token',
            refreshToken: 'dummy.refresh.token',
          );
      container.read(authProvider.notifier).setRole('FARMER');
      container.read(userProvider.notifier).update(userName: 'Suresh');

      final router = GoRouter(
        initialLocation: '/profile',
        routes: [
          GoRoute(path: '/profile', builder: (_, __) => const ProfileScreen()),
          GoRoute(
            path: '/login',
            builder: (_, __) => const Scaffold(body: Text('Login Route')),
          ),
        ],
      );

      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pump();

      await tester.ensureVisible(find.text('Logout'));
      await tester.tap(find.text('Logout'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));

      // Confirmation dialog appears
      expect(
        find.text('Are you sure you want to log out of your AGRI KEY account?'),
        findsOneWidget,
      );

      await tester.tap(find.text('Logout').last);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));

      expect(find.text('Login Route'), findsOneWidget);
      expect(container.read(authProvider).accessToken, isEmpty);
      expect(container.read(authProvider).refreshToken, isEmpty);
      expect(container.read(userProvider).userName, isEmpty);

      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('access_token'), isNull);
      expect(prefs.getString('refresh_token'), isNull);
    },
  );
}
