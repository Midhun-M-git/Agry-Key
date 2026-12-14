import 'package:flutter/material.dart';
import '../i18n/translations.dart';

class VoiceCompanionDock extends StatelessWidget {
  final String langCode;
  final bool isListening;
  final bool isSpeaking;
  final VoidCallback onReadPage;
  final VoidCallback onToggleMic;
  final VoidCallback onOpenPictureMenu;

  const VoiceCompanionDock({
    super.key,
    required this.langCode,
    required this.isListening,
    required this.isSpeaking,
    required this.onReadPage,
    required this.onToggleMic,
    required this.onOpenPictureMenu,
  });

  @override
  Widget build(BuildContext context) {
    final s = stringsFor(langCode);
    return BottomAppBar(
      height: 74,
      color: Colors.white,
      elevation: 10,
      surfaceTintColor: Colors.white,
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceAround,
        children: [
          TextButton.icon(
            onPressed: onReadPage,
            icon: Icon(
              isSpeaking ? Icons.volume_off_rounded : Icons.volume_up_rounded,
              color: const Color(0xFF1B5E20),
            ),
            label: Text(
              isSpeaking ? s.stop : s.readPage,
              style: const TextStyle(
                color: Color(0xFF1B5E20),
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          GestureDetector(
            onTap: onToggleMic,
            child: Container(
              width: 60,
              height: 60,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: isListening ? Colors.red.shade600 : const Color(0xFF2E7D32),
                boxShadow: const [
                  BoxShadow(color: Colors.black26, blurRadius: 10, offset: Offset(0, 4)),
                ],
              ),
              child: Icon(
                isListening ? Icons.mic_off_rounded : Icons.mic_rounded,
                color: Colors.white,
                size: 30,
              ),
            ),
          ),
          IconButton(
            onPressed: onOpenPictureMenu,
            icon: const Icon(Icons.grid_view_rounded, color: Color(0xFF1B5E20), size: 28),
            tooltip: 'Menu',
          ),
        ],
      ),
    );
  }
}
