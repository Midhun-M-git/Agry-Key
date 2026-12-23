import 'package:shared_preferences/shared_preferences.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'core/app_state.dart';
import 'core/locale_provider.dart';
import 'l10n/app_localizations.dart';
import 'core/app_theme.dart';
import 'core/app_router.dart';
import 'services/api_service.dart';
import 'services/decision_service.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();

  // Clean status bar and navigation bar styling that does not overlap screen content
  SystemChrome.setSystemUIOverlayStyle(
    const SystemUiOverlayStyle(
      statusBarColor: Colors.transparent,
      statusBarIconBrightness: Brightness.dark,
      statusBarBrightness: Brightness.light,
      systemNavigationBarColor: Color(0xFFF8FBF5),
      systemNavigationBarDividerColor: Colors.transparent,
      systemNavigationBarIconBrightness: Brightness.dark,
    ),
  );

  runApp(const ProviderScope(child: AgriKeyApp()));
  ApiService.warmUp();
}

class AgriKeyApp extends ConsumerStatefulWidget {
  const AgriKeyApp({super.key});

  @override
  ConsumerState<AgriKeyApp> createState() => _AgriKeyAppState();
}

class _AgriKeyAppState extends ConsumerState<AgriKeyApp> {
  late final GoRouter _router;
  bool _handlingSessionExpiry = false;

  @override
  void initState() {
    super.initState();
    _router = AppRouter.create();
    _restoreTheme();
    ApiService.onSessionExpired = _onGlobalSessionExpired;
  }

  Future<void> _restoreTheme() async {
    final prefs = await SharedPreferences.getInstance();
    final name = prefs.getString(AppTheme.preferenceKey);
    if (mounted &&
        name != null &&
        ref.read(userProvider).selectedTheme == 'Green Harvest') {
      ref.read(userProvider.notifier).update(selectedTheme: name);
    }
  }

  @override
  void dispose() {
    if (ApiService.onSessionExpired == _onGlobalSessionExpired) {
      ApiService.onSessionExpired = null;
    }
    _router.dispose();
    super.dispose();
  }

  void _onGlobalSessionExpired() {
    if (!mounted || _handlingSessionExpiry) return;
    _handlingSessionExpiry = true;
    try {
      ref
          .read(authProvider.notifier)
          .setTokens(accessToken: '', refreshToken: '');
      ref.read(savedFarmProfileProvider.notifier).clear();
      final currentPath = _router.routerDelegate.currentConfiguration.uri.path;
      if (currentPath != '/login') {
        _router.go('/login');
      }
    } finally {
      _handlingSessionExpiry = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final currentLocale = ref.watch(localeProvider);
    return MaterialApp.router(
      debugShowCheckedModeBanner: false,
      theme: AppTheme.selected(
          ref.watch(userProvider.select((user) => user.selectedTheme))),
      locale: currentLocale,
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: _router,
    );
  }
}
