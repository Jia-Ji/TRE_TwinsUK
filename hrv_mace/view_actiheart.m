function fig = view_actiheart(recordingDir, outcomeFile, visibility)
% Stage 1 viewer. Call with no arguments inside the TRE.
if nargin < 1
    recordingDir = "/project/Internal_Data/I1334_29.08.2025/Actiheart_Study_GPR_Processed_Files";
end
if nargin < 2
    outcomeFile = "/project/DerivedOutcome_V3/mace_011226/outcomes.csv";
end
if nargin < 3
    visibility = "on";
end
epochMinutes = 1; % Provisional, as in the Python viewer.
activityUnit = "unit unconfirmed";
endpoints = ["MACE","MACE_sens","CVD","CVD_sens","CVM","CVM_sens","ACM"];
channels = ["bpm","act"];
timeColumn = "Real_Time";
indexColumn = "timepoint";
idColumn = "actiheart_id";
baselineColumn = "baseline_date";
deathColumn = "death_date";
linkColumns = ["APC_linked","OP_linked","ONS_linked","linkage_assumed"];

files = dir(fullfile(recordingDir, "*"));
files = files(~[files.isdir]);
names = string({files.name});
tokens = regexp(cellstr(names), '^([0-9]+)_.*_GPRProcessedFL(?:Data|Dtata)\.(?:csv|xlsx)$', ...
    'tokens', 'once', 'ignorecase');
keep = ~cellfun(@isempty, tokens);
fprintf('Files with unrecognised recording names: %d\n', nnz(~keep));
names = names(keep);
assert(~isempty(names), 'No recognised recordings in %s.', recordingDir);
ids = string(cellfun(@(token) token{1}, tokens(keep), 'UniformOutput', false));
recordingKeys = joinKey(ids);

outcomes = readStrings(outcomeFile);
assert(all(ismember([idColumn,"MACE_event"], string(outcomes.Properties.VariableNames))), ...
    'Expected actiheart_id and MACE_event in the supplied outcomes.');
outcomeKeys = joinKey(strtrim(outcomes.(idColumn)));
assert(~any(ismissing(outcomeKeys) | outcomeKeys == ""), 'Blank outcome identifier.');
assert(numel(unique(outcomeKeys)) == height(outcomes), 'Duplicate outcome join key.');
[matched, outcomeRows] = ismember(recordingKeys, outcomeKeys);
fprintf('Recording IDs without outcome rows: %d\n', numel(unique(recordingKeys(~matched))));
fprintf('Outcome IDs without recordings: %d\n', numel(setdiff(outcomeKeys, recordingKeys)));

fig = uifigure('Name','TwinsUK Actiheart viewer','Position',[80 70 1210 850], ...
    'Visible',visibility);
layout = uigridlayout(fig, [8 1]);
layout.RowHeight = {34,24,'1x','1x','1x',44,210,24};
controls = uigridlayout(layout,[1 6]);
controls.ColumnWidth = {105,'1x',88,88,104,100};
controls.Padding = [0 0 0 0];
uilabel(controls,'Text','Participant ID');
search = uieditfield(controls,'text','ValueChangedFcn',@findRecording, ...
    'Tooltip','Enter an Actiheart ID or full recording stem');
uibutton(controls,'Text','Previous','ButtonPushedFcn',@previousRecording);
uibutton(controls,'Text','Next','ButtonPushedFcn',@nextRecording);
uibutton(controls,'Text','Reset zoom','ButtonPushedFcn',@(~,~) resetZoom());
counter = uilabel(controls);
recordingLabel = uilabel(layout,'FontWeight','bold');
hr = uiaxes(layout,'Tag','HR');
pa = uiaxes(layout,'Tag','PA');
clinical = uiaxes(layout,'Tag','Clinical');
summary = uitextarea(layout,'Editable','off');
history = uitable(layout,'Tag','Outcomes','ColumnName', ...
    {'Endpoint','Supplied event / timing','Code','Source','Days from baseline','Follow-up days','Supplied status'}, ...
    'ColumnWidth',{85,230,75,75,115,105,300});
status = uilabel(layout,'Tag','Status');
current = 1;
fullLimits = [];
select(current);

    function previousRecording(~,~)
        select(current-1);
    end

    function nextRecording(~,~)
        select(current+1);
    end

    function select(position)
        current = mod(position-1, numel(names))+1;
        counter.Text = sprintf('%d / %d',current,numel(names));
        recordingLabel.Text = ids(current) + "   |   " + names(current);
        search.Value = ids(current);
        status.Text = "";
        history.Data = cell(0,7);
        summary.Value = "";
        fullLimits = [];
        linkaxes([hr,pa],'off');
        % Recreate the x rulers when switching between elapsed and datetime plots.
        cla(hr,'reset');
        cla(pa,'reset');
        cla(clinical,'reset');
        try
            [time, values, first, last, missing, spacing] = readRecording( ...
                fullfile(recordingDir,names(current)),timeColumn,indexColumn,channels,epochMinutes);
            plot(hr,time,values(:,1),'.-','MarkerSize',3);
            plot(pa,time,values(:,2),'.-','MarkerSize',3,'Color',[0.16 0.49 0.25]);
            ylabel(hr,'HR (bpm)');
            ylabel(pa,"act (" + activityUnit + ")");
            if isnat(last)
                xlabel(pa,'Elapsed minutes (configured epoch)');
                span = max(time)-min(time);
            else
                xlabel(pa,'Recording time');
                span = minutes(last-first);
            end
            linkaxes([hr, pa],'x');
            fullLimits = xlim(pa);
            row = outcomes([], :);
            if matched(current)
                row = outcomes(outcomeRows(current), :);
            end
            [history.Data, clinicalSummary] = drawClinical(clinical,row,endpoints,first,last, ...
                baselineColumn,deathColumn,linkColumns);
            summary.Value = [sprintf(['Span %.1f min | Median spacing %.2f min | Gap threshold %.1f min' ...
                ' | Missing rows HR %d, PA %d'],span,spacing,epochMinutes,missing(1),missing(2)); clinicalSummary];
        catch err
            status.Text = "Could not display recording. " + string(err.message);
        end
        hr.Tag = 'HR';
        pa.Tag = 'PA';
        clinical.Tag = 'Clinical';
        % Keep local navigation controls in the axes toolbar.
        for ax = [hr, pa, clinical]
            axtoolbar(ax, {'pan','zoomin','zoomout','restoreview'});
        end
    end

    function findRecording(~, event)
        target = strtrim(string(event.Value));
        stems = regexprep(names,'\.[^.]+$','');
        found = find(stems == target | recordingKeys == joinKey(target),1);
        if isempty(found)
            status.Text = 'No matching Actiheart ID or recording stem.';
        else
            select(found);
        end
    end

    function resetZoom()
        if ~isempty(fullLimits)
            xlim(pa,fullLimits);
            ylim(hr,'auto');
            ylim(pa,'auto');
        end
    end
end

function data = readStrings(path, wanted)
options = detectImportOptions(path,'VariableNamingRule','preserve');
if nargin > 1
    options.SelectedVariableNames = intersect(wanted,string(options.VariableNames),'stable');
end
options = setvartype(options,options.SelectedVariableNames,'string');
data = readtable(path,options);
end

function key = joinKey(id)
% The producer drops numeric left padding for the join. Keep labels intact.
key = regexprep(id,'^0+(?=[0-9]+$)','');
end

function [time, values, first, last, missing, spacing] = readRecording(path,timeCol,indexCol,channels,epoch)
data = readStrings(path,[timeCol,indexCol,channels]);
columns = string(data.Properties.VariableNames);
assert(height(data)>0 && all(ismember(channels,columns)), 'Expected nonempty bpm and act columns.');
values = str2double(data{:,cellstr(channels)});
missing = sum(isnan(values),1);
dates = NaT(height(data),1);
if ismember(timeCol,columns)
    dates = parseDates(data.(timeCol));
end
first = NaT;
last = NaT;
if all(~isnat(dates))
    first = dates(1);
    last = dates(end);
    time = dates;
    step = minutes(epoch);
    spaces = minutes(diff(time));
else
    assert(ismember(indexCol,columns),'Elapsed display requires timepoint.');
    index = str2double(data.(indexCol));
    time = (index-index(1))*epoch;
    step = epoch;
    spaces = diff(time);
end
assert(all(spaces>0 & isfinite(spaces)) && ~any(ismissing(time)), ...
    'Recording times must be present and strictly increasing.');
spacing = median(spaces);
% Add one empty plotting row per gap. Do not interpolate or count inserted rows.
gaps = find(spaces>epoch);
[time, order] = sort([time;time(gaps)+step]);
values = [values;nan(numel(gaps),2)];
values = values(order,:);
end

function dates = parseDates(text)
text = strtrim(string(text));
dates = NaT(size(text));
text = replace(text,"T"," ");
formats = ["yyyy-MM-dd","yyyy-MM-dd HH:mm","yyyy-MM-dd HH:mm:ss", ...
    "dd/MM/yyyy","dd/MM/yyyy HH:mm","dd/MM/yyyy HH:mm:ss"];
patterns = ["^\d{4}-\d\d-\d\d$","^\d{4}-\d\d-\d\d \d\d:\d\d$", ...
    "^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$", ...
    "^\d{1,2}/\d{1,2}/\d{4}$","^\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d\d$", ...
    "^\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d\d:\d\d$"];
for k = 1:numel(formats)
    present = find(~ismissing(text));
    match = present(matches(text(present),regexpPattern(patterns(k))));
    if ~isempty(match)
        dates(match) = datetime(text(match),'InputFormat',formats(k));
    end
end
blank = ismissing(text) | text == "" | strcmpi(text,"nan") | strcmpi(text,"nat");
assert(~any(isnat(dates) & ~blank),'Unrecognised date format in viewer input.');
dates(ismember(dates,[datetime(1800,1,1),datetime(1801,1,1)])) = NaT;
dates.Format = 'yyyy-MM-dd';
end

function [details, summary] = drawClinical(ax,row,endpoints,first,last,baselineColumn,deathColumn,linkColumns)
hold(ax,'on');
lanes = ["Recording",endpoints,"Death"];
yticks(ax,1:numel(lanes));
yticklabels(ax,lanes);
ax.TickLabelInterpreter = 'none';
ylim(ax,[0.5 numel(lanes)+0.5]);
if isnat(last)
    xlabel(ax,'Calendar placement unavailable');
else
    xlabel(ax,'Years relative to last recorded epoch');
    xline(ax,0,'Color',[0.75 0.75 0.75]);
    plot(ax,[days(first-last)/365.25,0],[1,1],'o-','Color',[0.3 0.3 0.3]);
end
baseline = parseDates(field(row,baselineColumn));
death = parseDates(field(row,deathColumn));
if ~isnat(death) && ~isnat(last)
    plot(ax,days(death-last)/365.25,numel(lanes),'kx');
end
links = "Unknown linkage (no matching outcome row)";
if height(row)
    links = "APC " + label(field(row,linkColumns(1))) + " | OP " + label(field(row,linkColumns(2))) ...
        + " | ONS " + label(field(row,linkColumns(3))) + " | assumed " + label(field(row,linkColumns(4)));
end
summary = links + " | Baseline " + dateLabel(baseline) + " | Death " + dateLabel(death) ...
    + " | Coverage end unverified";
details = strings(numel(endpoints),7);
for k = 1:numel(endpoints)
    name = endpoints(k);
    date = parseDates(field(row,name+"_event_date"));
    flag = label(field(row,name+"_event"));
    timing = "Event status unknown";
    if ismember(lower(flag),["0","0.0","false"])
        timing = "No recorded incident event";
    elseif ismember(lower(flag),["1","1.0","true"])
        timing = "Recorded event, date unknown";
    end
    elapsed = "unknown";
    if ~isnat(date)
        timing = dateLabel(date);
        if ~isnat(last)
            day = dateshift(date,'start','day');
            boundaries = dateshift([first,last],'start','day');
            if day < boundaries(1)
                relation = "before recording";
            elseif day > boundaries(2)
                relation = "after recording";
            elseif any(day == boundaries)
                relation = "recording boundary day";
            else
                relation = "during recording";
            end
            timing = timing + " (" + relation + ")";
            plot(ax,days(date-last)/365.25,k+1,'o','Color',[0.78 0.2 0.17]);
        end
        if ~isnat(baseline)
            elapsed = string(days(diff(dateshift([baseline,date],'start','day'))));
        end
    end
    status = "Eligible " + label(field(row,name+"_eligible"));
    if ismember(name+"_prevalent",string(row.Properties.VariableNames))
        status = status + " | Prevalent " + label(field(row,name+"_prevalent"));
    end
    reason = field(row,name+"_ineligible_reason");
    if ~ismissing(reason) && reason ~= ""
        status = status + " | " + reason;
    end
    details(k,:) = [name,timing,label(field(row,name+"_event_code")),label(field(row,name+"_event_source")), ...
        elapsed,label(field(row,name+"_fu_days")),status];
end
details = cellstr(details);
hold(ax,'off');
end

function value = field(row,column)
value = string(missing);
if height(row) && ismember(column,string(row.Properties.VariableNames))
    value = row.(column);
end
end

function text = label(value)
text = value;
if ismissing(value) || value == ""
    text = "unknown";
end
end

function text = dateLabel(date)
text = "unknown";
if ~isnat(date)
    text = string(date,'yyyy-MM-dd');
end
end
