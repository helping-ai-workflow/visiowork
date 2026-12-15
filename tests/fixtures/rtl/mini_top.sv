`ifndef NO_EXTRA
`define EXTRA 1
`endif
module leaf #(parameter int W = 4) (
  input  logic         clk,
  input  logic [W-1:0] d,
  output logic [W-1:0] q
);
  logic [W-1:0] stage;
  always_ff @(posedge clk) begin
    stage <= d;
    q     <= stage;
  end
endmodule

module mid #(parameter int W = 4) (
  input  logic         clk,
  input  logic [W-1:0] din,
  output logic [W-1:0] dout
);
  logic [W-1:0] mid_net;
  leaf #(.W(W)) u_b (.clk(clk), .d(din), .q(mid_net));
  assign dout = mid_net;
endmodule

module mini_top #(parameter int W = 4) (
  input  logic         clk,
  input  logic [W-1:0] a,
  output logic [W-1:0] y
);
  logic [W-1:0] top_wire;
  mid #(.W(W)) u_a (.clk(clk), .din(a), .dout(top_wire));
  assign y = top_wire;
endmodule
