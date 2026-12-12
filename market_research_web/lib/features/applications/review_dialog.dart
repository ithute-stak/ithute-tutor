import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import '../../core/theme/ithute_theme.dart';
import 'application_data.dart';
import 'review_bloc.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'review_widgets.dart';

bool canMakeDecision(BuildContext context) =>
    MediaQuery.sizeOf(context).width >= 900 &&
    defaultTargetPlatform != TargetPlatform.android &&
    defaultTargetPlatform != TargetPlatform.iOS;

class ReviewDialog extends StatefulWidget {
  const ReviewDialog({super.key, required this.api, required this.id});
  final ApplicationApi api;
  final String id;
  @override
  State<ReviewDialog> createState() => _ReviewDialogState();
}

class _ReviewDialogState extends State<ReviewDialog> {
  late final ReviewBloc bloc = ReviewBloc(widget.api, widget.id)..add(const ReviewRequested());
  final note = TextEditingController();
  @override
  void dispose() {
    note.dispose();
    bloc.close();
    super.dispose();
  }

  void reload() {
    note.clear();
    bloc.add(const ReviewRequested());
  }

  Future<void> save(ReviewDetails item) async {
    final action = bloc.state.selected;
    if (action == null || bloc.state.saving || !canMakeDecision(context)) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Confirm decision'),
        content: Text(
          '${item.name}\n${item.course} · ${item.intake}\n\n${item.status.label} → ${action.label}'
          '${action == ApplicationStatus.withdrawn ? "\n\nWithdrawal is final." : ""}',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Confirm'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true || !canMakeDecision(context)) return;
    bloc.add(DecisionConfirmed(action, note.text));
  }

  Widget problem(String message) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(message, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          TextButton.icon(
            onPressed: reload,
            icon: const Icon(Icons.refresh),
            label: const Text('Reload application'),
          ),
        ],
      );

  @override
  Widget build(BuildContext context) => BlocConsumer<ReviewBloc, ReviewState>(
      bloc: bloc,
      listenWhen: (_, s) => s.saved,
      listener: (context, s) => Navigator.pop(context, s.selected),
      builder: (context, state) {
        final saving = state.saving;
        final selected = state.selected;
        final failure = state.error;
        return PopScope(
          canPop: !saving,
          child: Dialog(
            insetPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 22),
            backgroundColor: Colors.white,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 580),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(22, 12, 10, 8),
                    child: Row(
                      children: [
                        const Expanded(
                          child: Text(
                            'Application details',
                            style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
                          ),
                        ),
                        IconButton(
                          onPressed: saving ? null : () => Navigator.pop(context),
                          tooltip: 'Close',
                          icon: const Icon(Icons.close),
                        ),
                      ],
                    ),
                  ),
                  const Divider(height: 1),
                  Flexible(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.all(22),
                      child: Builder(
                        builder: (context) {
                          final item = state.item;
                          if (item == null)
                            return state.error == null
                                ? const LinearProgressIndicator()
                                : problem(state.error!);
                          return Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              _Profile(item),
                              if (canMakeDecision(context) && item.actions.isNotEmpty) ...[
                                const SizedBox(height: 18),
                                if (failure != null)
                                  problem(failure)
                                else ...[
                                  if (!item.places.available &&
                                      item.actions.contains(ApplicationStatus.accepted))
                                    const Padding(
                                      padding: EdgeInsets.only(bottom: 12),
                                      child: Text('No places available. Acceptance is disabled.'),
                                    ),
                                  DropdownButtonFormField<ApplicationStatus>(
                                    isExpanded: true,
                                    initialValue: selected,
                                    decoration: const InputDecoration(labelText: 'Decision'),
                                    items: [
                                      for (final action in item.actions)
                                        DropdownMenuItem(
                                          value: action,
                                          enabled: action != ApplicationStatus.accepted ||
                                              item.places.available,
                                          child: Text(
                                            action == ApplicationStatus.review &&
                                                    item.status == ApplicationStatus.rejected
                                                ? 'Reopen for review'
                                                : action.action,
                                          ),
                                        ),
                                    ],
                                    onChanged:
                                        saving ? null : (v) => bloc.add(DecisionSelected(v)),
                                  ),
                                  const SizedBox(height: 12),
                                  TextField(
                                    controller: note,
                                    enabled: !saving,
                                    minLines: 1,
                                    maxLines: 4,
                                    maxLength: 500,
                                    decoration: const InputDecoration(
                                      labelText: 'Internal note (optional)',
                                    ),
                                  ),
                                  FilledButton(
                                    onPressed:
                                        saving || selected == null ? null : () => save(item),
                                    child: Text(saving ? 'Saving…' : 'Save decision'),
                                  ),
                                ],
                              ] else if (!canMakeDecision(context))
                                const Padding(
                                  padding: EdgeInsets.only(top: 16),
                                  child: Text(
                                    'Read-only. Use a computer to make a decision.',
                                    style: TextStyle(color: muted),
                                  ),
                                ),
                              const SizedBox(height: 24),
                              _History(item),
                            ],
                          );
                        },
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        );
      });
}

class _Profile extends StatelessWidget {
  const _Profile(this.item);
  final ReviewDetails item;
  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 10,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(item.name, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 23)),
              StatusBadge(item.status),
            ],
          ),
          const SizedBox(height: 8),
          SelectableText(
            item.phone,
            style: const TextStyle(color: teal, fontWeight: FontWeight.bold, fontSize: 16),
          ),
          const SizedBox(height: 6),
          SelectableText(
            'Reference  ${item.id}',
            style: const TextStyle(color: muted, fontSize: 13),
          ),
          const SizedBox(height: 4),
          Text(
            item.consent
                ? 'Adult and consent confirmed · ${item.consentVersion}'
                : 'Consent unconfirmed',
            style: const TextStyle(color: muted, fontSize: 13),
          ),
          const SizedBox(height: 16),
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(color: canvas, borderRadius: BorderRadius.circular(14)),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  item.course,
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 17),
                ),
                Text(
                  "${item.intake} · ${item.fee == null ? 'Tuition unset' : 'M${item.fee!.toStringAsFixed(2)}'}",
                ),
                const SizedBox(height: 12),
                CapacityBar(item.places),
              ],
            ),
          ),
        ],
      );
}

class _History extends StatelessWidget {
  const _History(this.item);
  final ReviewDetails item;
  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            'Decision history',
            style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
          ),
          for (final event in item.history) ...[
            const SizedBox(height: 14),
            Text(
              "${ApplicationStatus.parse(event['previous_status']).label} → ${ApplicationStatus.parse(event['status']).label}",
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
            Text(event['reviewer'], style: const TextStyle(color: muted)),
            Text(
              reviewDate(context, DateTime.parse(event['decided_at']), time: true),
              style: const TextStyle(color: muted, fontSize: 13),
            ),
            if (event['note'] != '') Text(event['note']),
          ],
          const SizedBox(height: 14),
          const Text('Application submitted', style: TextStyle(fontWeight: FontWeight.w700)),
          Text(
            reviewDate(context, item.submitted, time: true),
            style: const TextStyle(color: muted, fontSize: 13),
          ),
        ],
      );
}
