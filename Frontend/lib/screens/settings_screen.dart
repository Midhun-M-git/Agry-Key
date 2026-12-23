import 'theme_selection_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';
import '../core/api_config.dart';
import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../l10n/app_localizations.dart';
import '../services/update_service.dart';
import 'language_selection_screen.dart';

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final l10n = context.l10n;
    final currentLocale = ref.watch(localeProvider);
    final activeCode = currentLocale.languageCode;
    final ml = l10n.isMalayalam;
    const enOptionLabel = 'English';
    const mlOptionLabel = 'മലയാളം';
    Future<void> openPermissions() async {
      try {
        if (await Geolocator.openAppSettings()) return;
      } catch (_) {
        // Some devices do not expose the system settings shortcut.
      }
      if (!context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(ml
              ? 'ഫോണിലെ ക്രമീകരണങ്ങളിൽ AgriKey തുറക്കുക.'
              : 'Open AgriKey in your phone’s app settings.')));
    }

    final hiOptionLabel = "Hindi ${l10n.settingsUnreviewed}";
    final taOptionLabel = "Tamil ${l10n.settingsUnreviewed}";
    final versionLabel =
        "${l10n.settingsAppVersionPrefix} ${ApiConfig.appVersion}";

    final dropdownItems = <DropdownMenuItem<String>>[
      DropdownMenuItem(
        value: 'en',
        child: Text(enOptionLabel),
      ),
      DropdownMenuItem(
        value: 'ml',
        child: Text(mlOptionLabel),
      ),
    ];

    if (LanguageSelectionScreen.showUnreviewedLanguages) {
      dropdownItems.addAll([
        DropdownMenuItem(
          value: 'hi',
          child: Text(hiOptionLabel),
        ),
        DropdownMenuItem(
          value: 'ta',
          child: Text(taOptionLabel),
        ),
      ]);
    }

    return Scaffold(
      appBar: AppBar(
        title: Text(l10n.navSettings),
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
      ),
      body: ListView(
        children: [
          ListTile(
            leading: const Icon(
              Icons.language,
              color: Colors.green,
            ),
            title: Text(l10n.settingsLanguageTitle),
            subtitle: DropdownButton<String>(
              isExpanded: true,
              itemHeight: null,
              value: dropdownItems.any((item) => item.value == activeCode)
                  ? activeCode
                  : 'en',
              items: dropdownItems,
              onChanged: (value) {
                if (value == null) return;
                final fullLang = value == 'ml'
                    ? 'Malayalam'
                    : (value == 'hi'
                        ? 'Hindi'
                        : (value == 'ta' ? 'Tamil' : 'English'));
                ref.read(languageProvider.notifier).setLanguage(fullLang);
                ref
                    .read(localeProvider.notifier)
                    .setLocale(Locale(value), isExplicit: true);
              },
            ),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(Icons.palette_outlined),
            title: Text(ml ? 'നിറവും രാത്രി മോഡും' : 'Colors and night mode'),
            onTap: () => Navigator.of(context).push(MaterialPageRoute(
                builder: (_) => const ThemeSelectionScreen())),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.notifications,
              color: Colors.green,
            ),
            title: Text(l10n.settingsNotificationsTitle),
            subtitle: Text(ml
                ? 'ഫോണിൽ അറിയിപ്പുകൾ ക്രമീകരിക്കുക'
                : 'Manage notifications in phone settings'),
            onTap: openPermissions,
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.lock,
              color: Colors.green,
            ),
            title: Text(l10n.settingsPrivacyTitle),
            subtitle: Text(ml
                ? 'ലൊക്കേഷൻ, മൈക്ക്, ക്യാമറ അനുമതികൾ'
                : 'Review location, microphone and camera permissions'),
            onTap: openPermissions,
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.help_outline,
              color: Colors.green,
            ),
            title: Text(l10n.settingsHelpTitle),
            subtitle: Text(ml
                ? 'വില, വിള നിർദേശം, ശബ്ദം'
                : 'Market prices, crop advice and voice input'),
            onTap: () => showDialog<void>(
                context: context,
                builder: (dialog) => AlertDialog(
                      title: Text(l10n.settingsHelpTitle),
                      content: SingleChildScrollView(
                          child: Text(ml
                              ? 'വിലകൾ കാണാൻ ജില്ല തിരഞ്ഞെടുക്കുക. വില രേഖപ്പെടുത്തിയ തീയതി പരിശോധിക്കുക.\n\nസീസൺ പട്ടികയിലെ വിളകൾക്ക് ലാഭം സ്ഥിരീകരിച്ചിട്ടില്ല. നടുന്നതിനു മുമ്പ് കൃഷി ഓഫീസറോട് ചോദിക്കുക.\n\nശബ്ദം ലഭ്യമല്ലെങ്കിൽ ടൈപ്പ് ചെയ്യാം.'
                              : 'To check market prices, choose a district and check the observation date.\n\nSeasonal crops have no verified return. Confirm soil and water needs with a local agricultural officer before planting.\n\nIf voice input is unavailable, type in the same field.')),
                      actions: [
                        TextButton(
                            onPressed: () => Navigator.pop(dialog),
                            child: Text(MaterialLocalizations.of(dialog)
                                .closeButtonLabel))
                      ],
                    )),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.system_update_rounded,
              color: Colors.green,
            ),
            title: Text(l10n.settingsAppUpdateTitle),
            subtitle: Text('$versionLabel\n${l10n.settingsAppUpdateCheck}'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => UpdateService.checkForUpdate(context, manual: true),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.info_outline,
              color: Colors.green,
            ),
            title: Text(l10n.settingsAboutTitle),
            subtitle: Text(l10n.settingsAboutSubtitle),
            onTap: () => showAboutDialog(
                context: context,
                applicationName: l10n.appTitle,
                applicationVersion: ApiConfig.appVersion),
          ),
        ],
      ),
    );
  }
}
