import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../core/theme/ithute_theme.dart';
import 'admin_bloc.dart';

class AccountRow extends StatelessWidget {
  const AccountRow({super.key, required this.account, required this.state, required this.desktop});
  final AdminAccount account;
  final AdminState state;
  final bool desktop;

  @override
  Widget build(BuildContext context) {
    final bloc = context.read<AdminBloc>();
    final selected = state.confirming == account && desktop;
    final expanded = state.historyFor == account.email;
    final person = Row(children: [
      CircleAvatar(
        radius: 20,
        backgroundColor: const Color(0xffe7f5f1),
        foregroundColor: teal,
        child: Icon(account.manager ? Icons.admin_panel_settings_outlined : Icons.person_outline),
      ),
      const SizedBox(width: 12),
      Expanded(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(account.email, style: const TextStyle(fontWeight: FontWeight.w600, color: ink)),
          const SizedBox(height: 3),
          Text(account.manager ? 'Account manager' : 'Administrator',
              style: const TextStyle(color: muted, fontSize: 13)),
        ]),
      ),
    ]);
    final (background, foreground) = account.suspended
        ? (const Color(0xffffebe8), const Color(0xffa23122))
        : account.pending
            ? (const Color(0xfffff3d9), const Color(0xff86550b))
            : (const Color(0xffe4f6ef), const Color(0xff096459));
    final actions = Wrap(
      spacing: 8,
      runSpacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
          decoration: BoxDecoration(color: background, borderRadius: BorderRadius.circular(18)),
          child: Text(account.status,
              style: TextStyle(color: foreground, fontSize: 12, fontWeight: FontWeight.w700)),
        ),
        if (account.history.isNotEmpty)
          IconButton(
            tooltip: expanded ? 'Hide access history' : 'Show access history',
            icon: Icon(expanded ? Icons.expand_less : Icons.history_rounded, color: muted),
            onPressed: state.busy || state.editing
                ? null
                : () => bloc.add(HistoryToggled(account.email)),
          ),
        if (desktop && !account.manager && !state.editing && !selected)
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(
              minimumSize: const Size(0, 44),
              foregroundColor: account.suspended ? teal : const Color(0xffa23122),
            ),
            icon: Icon(account.suspended ? Icons.play_circle_outline : Icons.pause_circle_outline,
                size: 18),
            label: Text(account.action),
            onPressed: state.busy ? null : () => bloc.add(AccessPrompted(account)),
          ),
      ],
    );
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      LayoutBuilder(builder: (context, size) {
        if (size.maxWidth < 790 || MediaQuery.textScalerOf(context).scale(14) > 16) {
          return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            person,
            const SizedBox(height: 10),
            actions,
          ]);
        }
        return Row(children: [
          Expanded(child: person),
          const SizedBox(width: 12),
          actions,
        ]);
      }),
      if (selected) _Confirmation(account),
      if (expanded) _History(account.history),
    ]);
  }
}

class _Confirmation extends StatelessWidget {
  const _Confirmation(this.account);
  final AdminAccount account;

  @override
  Widget build(BuildContext context) {
    final bloc = context.read<AdminBloc>();
    final reactivate = account.suspended;
    return Semantics(
      liveRegion: true,
      child: Container(
        margin: const EdgeInsets.only(top: 14),
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: canvas, borderRadius: BorderRadius.circular(14)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('${account.action} access for ${account.email}?',
              style: const TextStyle(fontWeight: FontWeight.w700, color: ink)),
          const SizedBox(height: 5),
          Text(reactivate
              ? 'They can sign in again with their existing password.'
              : 'This ends all their Tutor dashboard sessions and blocks new sign-ins.',
              style: const TextStyle(color: muted, height: 1.4)),
          const SizedBox(height: 14),
          Wrap(alignment: WrapAlignment.end, spacing: 12, runSpacing: 8, children: [
            OutlinedButton(
              onPressed: () => bloc.add(const AccessPrompted(null)),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => bloc.add(AccessConfirmed(account)),
              style: FilledButton.styleFrom(
                backgroundColor: reactivate ? teal : const Color(0xffaa3322),
              ),
              child: Text(reactivate ? 'Reactivate access' : 'Suspend access'),
            ),
          ]),
        ]),
      ),
    );
  }
}

class _History extends StatelessWidget {
  const _History(this.entries);
  final List<AccessEntry> entries;

  @override
  Widget build(BuildContext context) {
    final format = MaterialLocalizations.of(context);
    return Container(
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(color: canvas, borderRadius: BorderRadius.circular(14)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('Recent access changes',
            style: TextStyle(fontWeight: FontWeight.w700, color: ink)),
        for (final entry in entries) ...[
          const SizedBox(height: 12),
          Text('${entry.suspended ? 'Suspended' : 'Reactivated'} by ${entry.actor}',
              style: const TextStyle(color: ink)),
          Text('${format.formatMediumDate(entry.time)} ${entry.time.year} · '
              '${format.formatTimeOfDay(TimeOfDay.fromDateTime(entry.time))}',
              style: const TextStyle(color: muted, fontSize: 13)),
        ],
      ]),
    );
  }
}
