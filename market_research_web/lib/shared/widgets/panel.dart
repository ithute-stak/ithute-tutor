import 'package:flutter/material.dart';

/// Shared, low-elevation surface for content and analytics.
class IthutePanel extends StatelessWidget {
  const IthutePanel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(20),
  });

  final Widget child;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) => Container(
    decoration: BoxDecoration(
      color: Colors.white,
      border: Border.all(color: const Color(0xffdce7e4)),
      borderRadius: BorderRadius.circular(20),
      boxShadow: const [
        BoxShadow(
          color: Color(0x08102c35),
          blurRadius: 20,
          offset: Offset(0, 6),
        ),
      ],
    ),
    padding: padding,
    child: child,
  );
}
