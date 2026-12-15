// Generic black-box example (own code): a data synchronizer built around a pulse synchronizer instance.
// data_sync captures din into dout in the clk_d domain when the load event, carried across by u_event (pulse_sync),
// arrives there; din is held stable by the sender until then (qualified data). Drawn by
// skills/drawing-logic-schematic/example-blackbox.yaml (u_event as a black box) and example-blackbox-pulse_sync.yaml (its insides).

module pulse_sync #(
  parameter int STAGES = 2
) (
  input  logic clk_s,
  input  logic rst_s_n,
  input  logic pulse_s,
  input  logic clk_d,
  input  logic rst_d_n,
  output logic pulse_d
);
  logic              toggle_s;   // flips on every pulse_s (clk_s)
  logic [STAGES-1:0] sync_d;     // synchronizer stages (clk_d)
  logic              toggle_d;   // previous synchronized value

  always_ff @(posedge clk_s or negedge rst_s_n) begin
    if (!rst_s_n) toggle_s <= 1'b0;
    else          toggle_s <= toggle_s ^ pulse_s;
  end

  always_ff @(posedge clk_d or negedge rst_d_n) begin
    if (!rst_d_n) begin
      sync_d   <= '0;
      toggle_d <= 1'b0;
    end else begin
      sync_d   <= {sync_d[STAGES-2:0], toggle_s};
      toggle_d <= sync_d[STAGES-1];
    end
  end

  assign pulse_d = sync_d[STAGES-1] ^ toggle_d;
endmodule

module data_sync #(
  parameter int W = 8
) (
  input  logic         clk_s,
  input  logic         rst_s_n,
  input  logic         load,
  input  logic [W-1:0] din,
  input  logic         clk_d,
  input  logic         rst_d_n,
  output logic [W-1:0] dout,
  output logic         valid
);
  logic pulse_d;

  pulse_sync #(.STAGES(2)) u_event (
    .clk_s(clk_s), .rst_s_n(rst_s_n), .pulse_s(load),
    .clk_d(clk_d), .rst_d_n(rst_d_n), .pulse_d(pulse_d)
  );

  always_ff @(posedge clk_d or negedge rst_d_n) begin
    if (!rst_d_n)     dout <= '0;
    else if (pulse_d) dout <= din;
  end

  assign valid = pulse_d;
endmodule
