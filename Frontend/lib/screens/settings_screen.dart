import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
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
    final currentLangLabel = activeCode == 'ml' ? 'Malayalam' : 'English';
    final enOptionLabel = "English ${l10n.settingsReviewed}";
    final mlOptionLabel = "Malayalam ${l10n.settingsReviewed}";
    final hiOptionLabel = "Hindi ${l10n.settingsUnreviewed}";
    final taOptionLabel = "Tamil ${l10n.settingsUnreviewed}";
    final versionLabel = "${l10n.settingsAppVersionPrefix} ${ApiConfig.appVersion}";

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
            subtitle: Text(currentLangLabel),
            trailing: DropdownButton<String>(
              value: dropdownItems.any((item) => item.value == activeCode) ? activeCode : 'en',
              items: dropdownItems,
              onChanged: (value) {
                if (value == null) return;
                final fullLang = value == 'ml' ? 'Malayalam' : (value == 'hi' ? 'Hindi' : (value == 'ta' ? 'Tamil' : 'English'));
                ref.read(languageProvider.notifier).setLanguage(fullLang);
                ref.read(localeProvider.notifier).setLocale(Locale(value), isExplicit: true);
              },
            ),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.notifications,
              color: Colors.green,
            ),
            title: Text(l10n.settingsNotificationsTitle),
            subtitle: Text(l10n.settingsNotificationsSubtitle),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.lock,
              color: Colors.green,
            ),
            title: Text(l10n.settingsPrivacyTitle),
            subtitle: Text(l10n.settingsPrivacySubtitle),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.help_outline,
              color: Colors.green,
            ),
            title: Text(l10n.settingsHelpTitle),
            subtitle: Text(l10n.settingsHelpSubtitle),
          ),
          const Divider(),
          ListTile(
            leading: const Icon(
              Icons.system_update_rounded,
              color: Colors.green,
            ),
            title: Text(l10n.settingsAppUpdateTitle),
            subtitle: Text(versionLabel),
            trailing: Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(
                color: Colors.green.shade50,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: Colors.green.shade200),
              ),
              child: Text(
                l10n.settingsAppUpdateCheck,
                style: const TextStyle(
                  color: Colors.green,
                  fontWeight: FontWeight.bold,
                  fontSize: 12,
                ),
              ),
            ),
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
          ),
        ],
      ),
    );
  }
}
