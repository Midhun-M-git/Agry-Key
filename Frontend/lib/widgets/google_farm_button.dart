import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../services/api_service.dart';
import '../services/token_service.dart';
import '../services/tts_service.dart';

/// The server supplies only its public OAuth audience. It independently
/// validates every identity. No Gmail, contacts or Drive scopes are requested.
class GoogleFarmButton extends ConsumerStatefulWidget {
  final bool link;
  const GoogleFarmButton({super.key, this.link = false});
  @override
  ConsumerState<GoogleFarmButton> createState() => _GoogleFarmButtonState();
}

class _GoogleFarmButtonState extends ConsumerState<GoogleFarmButton> {
  static const path = '/api/v1/auth/google';
  static Future<void>? _init;
  static String? _audience;
  bool available = false, busy = false, linked = false, retry = false;
  bool get current => mounted && ModalRoute.of(context)?.isCurrent == true;
  @override
  void initState() {
    super.initState();
    if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
      unawaited(_configure());
    }
  }

  Future<void> _configure() async {
    try {
      if (retry) setState(() => retry = false);
      var config = await ApiService.get('$path/config', requireAuth: false);
      if (mounted && config['success'] == false) {
        config = await ApiService.get('$path/config', requireAuth: false);
        if (mounted && config['success'] == false) setState(() => retry = true);
      }
      final id = config['client_id'];
      if (!mounted ||
          config['enabled'] != true ||
          id is! String ||
          !id.endsWith('.apps.googleusercontent.com')) {
        return;
      }
      _audience ??= id;
      if (_audience != id) return;
      await (_init ??= GoogleSignIn.instance.initialize(serverClientId: id));
      if (!mounted) return;
      setState(() => available = true);
      final prefs = await SharedPreferences.getInstance();
      if (!widget.link &&
          current &&
          prefs.getInt(TokenService.googleUserKey) != null &&
          prefs.getString(TokenService.googleAccountKey) != null &&
          !busy) {
        await _signIn(automatic: true);
      }
    } catch (_) {
      // The local planner and phone recovery remain available offline.
    }
  }

  Future<void> _signIn({bool automatic = false}) async {
    if (!current || busy) return;
    setState(() => busy = true);
    final ml = ref.read(localeProvider).languageCode == 'ml';
    String failure = ml
        ? 'വീണ്ടും ശ്രമിക്കൂ. കണക്കുകൾ ലോഗിൻ കൂടാതെ നോക്കാം.'
        : 'Try again, or use the farm tools without signing in.';
    try {
      if (!automatic) unawaited(TTSService.stop());
      final google = GoogleSignIn.instance;
      final account = automatic
          ? await google.attemptLightweightAuthentication()
          : await google.authenticate();
      if (account == null || !current) return;
      final prefs = await SharedPreferences.getInstance();
      if (!current ||
          (automatic &&
              prefs.getString(TokenService.googleAccountKey) != account.id)) {
        return;
      }
      final token = account.authentication.idToken;
      if (token == null || token.isEmpty) throw const FormatException();
      final body = {'id_token': token};
      if (widget.link) {
        final reply = await ApiService.requestJson(
            method: 'POST', endpoint: '$path/link', body: body);
        if (current && reply['linked'] == true) setState(() => linked = true);
        return;
      }
      final result = await ApiService.post(path, requireAuth: false, body: body)
          .timeout(const Duration(seconds: 24));
      if (!current) return;
      final access = result['access_token'],
          refresh = result['refresh_token'],
          user = result['user'];
      if (access is! String ||
          refresh is! String ||
          user is! Map ||
          user['id'] is! int ||
          user['role'] != 'FARMER' ||
          !TokenService.isTokenValid(access) ||
          !TokenService.isTokenValid(refresh)) {
        throw const FormatException();
      }
      if (!current ||
          (automatic &&
              prefs.getInt(TokenService.googleUserKey) != user['id'])) {
        return;
      }
      final phone = user['phone_number'] as String? ?? '';
      final name = user['full_name'] as String? ?? '';
      await TokenService.prepareGoogleSession(
          user['id'], phone, name, account.id);
      await TokenService.saveTokens(accessToken: access, refreshToken: refresh);
      if (!mounted || !current) return;
      final auth = ref.read(authProvider.notifier);
      auth.setTokens(accessToken: access, refreshToken: refresh);
      auth.setRole('FARMER');
      auth.setPhoneNumber(phone);
      ref.read(userProvider.notifier).update(userName: name);
      context
          .go(result['is_new_user'] == true ? '/location-setup' : '/dashboard');
    } catch (error) {
      if (error is GoogleSignInException &&
          error.code == GoogleSignInExceptionCode.canceled) {
        return;
      }
      if (error is ApiException && error.statusCode == 409) {
        failure = ml
            ? 'ഈ അക്കൗണ്ട് നേരത്തേ ബന്ധിപ്പിച്ചിട്ടുണ്ട്.'
            : 'This account already has a Google link.';
      }
      if (mounted && current && !automatic) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(failure)));
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ml = ref.watch(localeProvider).languageCode == 'ml';
    if (retry) {
      return TextButton.icon(
          onPressed: _configure,
          icon: const Icon(Icons.refresh),
          label:
              Text(ml ? 'Google വീണ്ടും ശ്രമിക്കൂ' : 'Retry Google sign-in'));
    }
    if (!available) return const SizedBox.shrink();
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 8),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          OutlinedButton.icon(
              onPressed: busy || linked ? null : () => _signIn(),
              style: OutlinedButton.styleFrom(
                  backgroundColor: Colors.white,
                  foregroundColor: const Color(0xff1f1f1f),
                  minimumSize: const Size(0, 48)),
              icon: linked
                  ? const Icon(Icons.check_circle)
                  : Image.asset('assets/images/google-signin.png',
                      width: 38, height: 38),
              label: Text(linked
                  ? (ml ? 'Google ബന്ധിപ്പിച്ചു' : 'Google linked')
                  : widget.link
                      ? (ml
                          ? 'ഈ കൃഷിയിടം Google അക്കൗണ്ടുമായി ബന്ധിപ്പിക്കൂ'
                          : 'Link this farm to Google')
                      : (ml
                          ? 'Google ഉപയോഗിച്ച് തുടരുക'
                          : 'Continue with Google'))),
          if (busy) const LinearProgressIndicator(),
          if (!widget.link)
            Text(
                ml
                    ? 'പഴയ കൃഷിയിടമുണ്ടോ? ആദ്യം ഫോൺ വഴി തുറന്ന് ക്രമീകരണങ്ങളിൽ Google ബന്ധിപ്പിക്കൂ.'
                    : 'Already have a farm? Open it by phone first, then link Google in Settings.',
                textAlign: TextAlign.center)
        ]));
  }
}
