import 'package:flutter/material.dart';
import '../../core/theme/ithute_theme.dart';

class MetricCard extends StatelessWidget {
  const MetricCard({
    super.key,
    required this.label,
    required this.value,
    required this.icon,
    this.accent = teal,
    this.featured = false,
  });

  final String label;
  final String value;
  final IconData icon;
  final Color accent;
  final bool featured;

  @override
  Widget build(BuildContext context) {
    final titleColor = featured ? const Color(0xffd4f3ee) : muted;
    final valueColor = featured ? Colors.white : ink;
    return Container(
      decoration: BoxDecoration(
        color: Colors.white,
        gradient: featured
            ? const LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [Color(0xff103e43), Color(0xff087f75)],
              )
            : null,
        border: Border.all(color: featured ? teal : const Color(0xffdce7e4)),
        borderRadius: BorderRadius.circular(18),
        boxShadow: const [
          BoxShadow(
            color: Color(0x0c102c35),
            blurRadius: 18,
            offset: Offset(0, 6),
          ),
        ],
      ),
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: featured
                  ? Colors.white.withValues(alpha: .16)
                  : accent.withValues(alpha: .10),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Icon(
              icon,
              color: featured ? Colors.white : accent,
              size: 22,
            ),
          ),
          const SizedBox(height: 12),
          Text(
            value,
            style: TextStyle(
              color: valueColor,
              fontSize: 30,
              height: 1.1,
              fontWeight: FontWeight.w800,
              letterSpacing: -1,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            label,
            style: TextStyle(
              color: titleColor,
              fontSize: 13,
              height: 1.3,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
  }
}
