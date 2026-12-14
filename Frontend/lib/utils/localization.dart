import '../core/app_state.dart';

class L10n {
  const L10n._();

  static String _activeLocaleCode = 'ml'; // Default to Malayalam

  static void setActiveLocale(String code) {
    _activeLocaleCode = code.toLowerCase();
    switch (_activeLocaleCode) {
      case 'ml':
        AppState.selectedLanguage = 'Malayalam';
        break;
      case 'ta':
        AppState.selectedLanguage = 'Tamil';
        break;
      case 'hi':
        AppState.selectedLanguage = 'Hindi';
        break;
      default:
        AppState.selectedLanguage = 'English';
    }
  }

  static String detectLanguageFromState(String state) {
    final lowerState = state.toLowerCase();
    if (lowerState.contains('kerala') || lowerState.contains('keralam')) {
      return 'ml';
    }
    if (lowerState.contains('tamil nadu') || lowerState.contains('tamilnadu')) {
      return 'ta';
    }
    return 'ml'; // Default to Malayalam for Indian farmers
  }

  static String get(
    String en,
    String ml, [
    String? hi,
    String? ta,
  ]) {
    final lang = AppState.selectedLanguage.toLowerCase();
    if (_activeLocaleCode == 'ml' || lang == 'malayalam' || lang == 'ml') {
      return ml.isNotEmpty ? ml : en;
    }
    if (lang == 'hindi' || lang == 'hi') {
      return (hi != null && hi.isNotEmpty) ? hi : en;
    }
    if (lang == 'tamil' || lang == 'ta') {
      return (ta != null && ta.isNotEmpty) ? ta : en;
    }
    return en;
  }
}
